"""Dispatch one authorized patch draft and hand its exact bytes to local staging."""
import argparse
import hashlib
import hmac
import json
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from core import encode, fingerprint
from studio_builder_handoff import prepare_builder, private_jobs, stage_builder_patch, touched_paths
from studio_literal_builder import LiteralBlocked
from studio_packet_verify import is_digest, load_packet
from task_io import AccessDenied, Action, Grant, Source, TaskIO

ADAPTER_ID = re.compile(r"[a-z][a-z0-9_-]{0,63}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS builder_dispatch_v1 (
    contract_sha256 TEXT PRIMARY KEY,
    plan_sha256 TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('started','rejected','produced')),
    patch BLOB,
    patch_sha256 TEXT,
    CHECK ((state = 'produced' AND patch IS NOT NULL AND patch_sha256 IS NOT NULL)
        OR (state != 'produced' AND patch IS NULL AND patch_sha256 IS NULL))
);
CREATE TABLE IF NOT EXISTS task_io_denials_v1 (
    id INTEGER PRIMARY KEY, task_sha256 TEXT NOT NULL, source TEXT NOT NULL,
    action TEXT NOT NULL, reason TEXT NOT NULL,
    UNIQUE(task_sha256, source, action, reason)
);
CREATE TRIGGER IF NOT EXISTS task_io_denials_v1_update
BEFORE UPDATE ON task_io_denials_v1 BEGIN SELECT RAISE(ABORT,'immutable denial'); END;
CREATE TRIGGER IF NOT EXISTS task_io_denials_v1_delete
BEFORE DELETE ON task_io_denials_v1 BEGIN SELECT RAISE(ABORT,'immutable denial'); END;
CREATE TRIGGER IF NOT EXISTS builder_dispatch_v1_update
BEFORE UPDATE ON builder_dispatch_v1
WHEN OLD.state != 'started' OR NEW.state = 'started'
     OR NEW.contract_sha256 != OLD.contract_sha256 OR NEW.plan_sha256 != OLD.plan_sha256
BEGIN SELECT RAISE(ABORT,'immutable dispatch'); END;
CREATE TRIGGER IF NOT EXISTS builder_dispatch_v1_delete
BEFORE DELETE ON builder_dispatch_v1
BEGIN SELECT RAISE(ABORT,'immutable dispatch'); END;
"""


class DispatchBlocked(ValueError):
    """Safe terminal or reconciliation reason for a local dispatch."""


def need(condition, reason):
    if not condition:
        raise DispatchBlocked(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def reserve(db, contract_digest, plan_digest):
    db.execute("BEGIN IMMEDIATE")
    try:
        prior = db.execute("SELECT * FROM builder_dispatch_v1 WHERE contract_sha256 = ?",
                           (contract_digest,)).fetchone()
        if prior is None:
            db.execute("INSERT INTO builder_dispatch_v1 VALUES (?,?,'started',NULL,NULL)",
                       (contract_digest, plan_digest))
            db.commit()
            return None
        need(prior["plan_sha256"] == plan_digest, "adapter_or_plan_changed")
        need(prior["state"] != "started", "adapter_outcome_unknown_reconcile_before_retry")
        need(prior["state"] == "produced", "adapter_output_previously_rejected")
        blob = prior["patch"]
        need(type(blob) is bytes and is_digest(prior["patch_sha256"])
             and hmac.compare_digest(sha(blob), prior["patch_sha256"]), "recorded_patch_unverified")
        db.commit()
        return blob
    except BaseException:
        db.rollback()
        raise


def record(db, contract_digest, state, patch=None):
    with db:
        result = db.execute(
            "UPDATE builder_dispatch_v1 SET state=?,patch=?,patch_sha256=? WHERE contract_sha256=? AND state='started'",
            (state, patch, None if patch is None else sha(patch), contract_digest),
        )
        need(result.rowcount == 1, "dispatch_reservation_lost")


def verify_scope(repo, payload, paths):
    try:
        changed = touched_paths(repo, payload)
    except (OSError, ValueError):
        raise DispatchBlocked("adapter_returned_invalid_patch") from None
    need(set(changed) <= set(paths), "adapter_returned_out_of_scope_patch")


def dispatch(repo, jobs_root, packet, order, approved_order, contract, approved_contract, adapter,
             *, background_notice=None):
    """Only trusted host code may choose an adapter; the brief cannot select it."""
    need(isinstance(contract, dict) and is_digest(approved_contract)
         and hmac.compare_digest(fingerprint(contract), approved_contract), "child_contract_unverified")
    try:
        paths = contract["context"]["authority"]["allow_paths"]
        expected = prepare_builder(repo, packet, order, approved_order, paths)
    except (OSError, ValueError, KeyError, TypeError):
        raise DispatchBlocked("parent_or_checkout_unverified") from None
    need(expected["contract"] == contract, "child_scope_unverified")
    adapter_id = adapter.adapter_id
    need(isinstance(adapter_id, str) and ADAPTER_ID.fullmatch(adapter_id), "invalid_adapter_identity")
    plan = {"version": "studio-builder-dispatch-v1", "adapter_id": adapter_id,
            "contract_sha256": approved_contract, "context_sha256": contract["context_sha256"],
            "effect": "propose_patch_only", "release_authorized": False}
    plan_digest = fingerprint(plan)
    root = private_jobs(jobs_root, Path(repo).resolve())
    journal = root / "dispatch.sqlite"
    need(not journal.is_symlink(), "dispatch_journal_unavailable")
    try:
        with closing(sqlite3.connect(journal, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            db.executescript(SCHEMA)
            def audit(event):
                with db:
                    db.execute("INSERT OR IGNORE INTO task_io_denials_v1(task_sha256,source,action,reason) VALUES (?,?,?,?)",
                               (approved_contract, event["source"], event["action"], event["reason"]))

            propose = Grant(Source.PATCH_REPLAY, Action.PROPOSE_PATCH, approved_contract)
            persist = Grant(Source.PATCH_REPLAY, Action.RETAIN, approved_contract)

            def persist_patch(candidate):
                verify_scope(repo, candidate, paths)
                record(db, approved_contract, "produced", candidate)

            with TaskIO(grants=(propose, persist), expires_at=order["expires_at"],
                        handlers={propose: adapter.propose, persist: persist_patch}, audit=audit) as scope:
                if background_notice is not None:
                    # A host may deliver a reference, never authority. The coding
                    # purpose has no connector grant regardless of urgency.
                    try:
                        scope.background_notice(*background_notice)
                    except AccessDenied:
                        pass
                try:
                    scope.check(Source.PATCH_REPLAY, Action.PROPOSE_PATCH, approved_contract)
                except AccessDenied:
                    raise DispatchBlocked("task_scope_inactive") from None
                patch = reserve(db, approved_contract, plan_digest)
                replayed = patch is not None
                if patch is None:
                    # No credentials, task gateway, or source references from background jobs cross this boundary.
                    request = json.loads(encode({"context": contract["context"], "dispatch_id": plan_digest}))
                    try:
                        handle = scope.request(Source.PATCH_REPLAY, Action.PROPOSE_PATCH, approved_contract, request)
                        patch = scope.read_local_result(handle)
                    except AccessDenied:
                        raise DispatchBlocked("task_scope_inactive") from None
                    except LiteralBlocked:
                        record(db, approved_contract, "rejected")
                        raise DispatchBlocked("approved_local_edit_rejected") from None
                    except Exception:
                        # An unknown adapter outcome must never become an automatic retry.
                        raise DispatchBlocked("adapter_outcome_unknown_reconcile_before_retry") from None
                    try:
                        scope.deliver(handle, Action.RETAIN, approved_contract)
                    except AccessDenied:
                        raise DispatchBlocked("task_scope_inactive") from None
                    except DispatchBlocked:
                        record(db, approved_contract, "rejected")
                        raise
                else:
                    verify_scope(repo, patch, paths)
    except sqlite3.Error:
        raise DispatchBlocked("dispatch_journal_unverified_reconcile_before_retry") from None

    staged = stage_builder_patch(repo, root / "candidates", packet, order, approved_order, contract,
                                 approved_contract, patch)
    receipt = {"plan": plan, "plan_sha256": plan_digest, "patch_sha256": sha(patch),
               "candidate_receipt_sha256": staged["receipt_sha256"], "release_authorized": False}
    need(staged["receipt"]["patch_sha256"] == receipt["patch_sha256"], "staged_patch_mismatch")
    return {**staged, "dispatch": receipt, "dispatch_sha256": fingerprint(receipt),
            "adapter_output_reused": replayed, "release_authorized": False}


def main(argv=None):
    from studio_offline_builder import OfflineBuilder

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("order", type=Path)
    parser.add_argument("child", type=Path)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--jobs-root", type=Path, required=True)
    parser.add_argument("--approved-order-digest", required=True)
    parser.add_argument("--approved-contract-digest", required=True)
    args = parser.parse_args(argv)
    try:
        packet, order, child = (load_packet(path) for path in (args.packet, args.order, args.child))
        result = dispatch(args.repo, args.jobs_root, packet, order["work_order"], args.approved_order_digest,
                          child["contract"], args.approved_contract_digest, OfflineBuilder())
    except DispatchBlocked as exc:
        print(json.dumps({"status": "dispatch_blocked", "reason": str(exc), "release_authorized": False}))
        return 1
    except (ValueError, OSError, KeyError, TypeError, RecursionError):
        print(json.dumps({"status": "dispatch_blocked", "reason": "unverified_inputs_or_staging",
                          "release_authorized": False}))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
