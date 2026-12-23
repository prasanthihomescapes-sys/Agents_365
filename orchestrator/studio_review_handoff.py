"""Bind candidate review to observed local evidence, never caller attestations."""
import argparse
import hmac
import json
import sqlite3
import sys
import time
from pathlib import Path

from core import encode, fingerprint
from studio_memory import AttemptIdentity, AttemptScratch, MemoryBlocked
from studio_packet_verify import InvalidPacket, is_digest, load_packet, verify_packet
from studio_shared_gates import AuditLedger, BOUND_POLICY_VERSION, GateError, policy_document, require
from studio_verification_runner import RunnerError, prepare, run, snapshot_digest, snapshot_entries
from studio_work_order import WorkOrderError, check

SCHEMA = """
CREATE TABLE IF NOT EXISTS bound_review_runs (
    request_id TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK(state IN ('running','finished')),
    result TEXT,
    result_sha256 TEXT,
    CHECK (
       (state='running' AND result IS NULL AND result_sha256 IS NULL)
       OR (state='finished' AND result IS NOT NULL AND result_sha256 IS NOT NULL)
    )
);
CREATE TRIGGER IF NOT EXISTS bound_review_no_rewrite BEFORE UPDATE ON bound_review_runs
WHEN OLD.state != 'running' OR NEW.state != 'finished' OR OLD.request_id != NEW.request_id
BEGIN SELECT RAISE(ABORT,'immutable review handoff'); END;
CREATE TRIGGER IF NOT EXISTS bound_review_no_delete BEFORE DELETE ON bound_review_runs
BEGIN SELECT RAISE(ABORT,'immutable review handoff'); END;
"""


PROOF_FIELDS = ("capsule_sha256", "candidate_sha256", "snapshot_sha256", "image_id", "profile",
                "exit_code", "output_sha256", "test_suite_passed", "status", "runtime",
                "release_authorized")


class ReviewBlocked(GateError):
    """A safe denial when no completed subject-bound audit can be returned."""
    def __init__(self, reason, message, *, missing=()):
        super().__init__(message)
        self.reason = reason
        self.missing = list(missing)

    def outcome(self):
        return {"status": "review_blocked", "reason": self.reason, "detail": str(self),
                "missing_evidence": self.missing, "audit": None,
                "authorized": False, "release_authorized": False}


def need(value, reason, message, *, missing=()):
    if not value:
        raise ReviewBlocked(reason, message, missing=missing)


def verify_launch_inputs(repo, packet, order, capsule, approved_capsule_digest, expected_policy_digest):
    policy = policy_document(BOUND_POLICY_VERSION)
    pin = fingerprint(policy)
    missing = [name for name, value in (("packet", packet), ("work_order", order),
                                        ("capsule", capsule), ("approved_capsule_digest", approved_capsule_digest),
                                        ("review_policy_digest", expected_policy_digest))
               if value is None or value == ""]
    need(not missing, "missing_review_evidence", "Required launch evidence is missing.", missing=missing)
    need(is_digest(expected_policy_digest) and hmac.compare_digest(expected_policy_digest, pin),
         "unverified_policy_provenance", "The bound review policy digest is not pinned.")
    need(isinstance(capsule, dict) and is_digest(approved_capsule_digest)
         and hmac.compare_digest(fingerprint(capsule), approved_capsule_digest),
         "unverified_capsule_provenance", "The separately approved capsule digest does not match.")
    need(capsule.get("profile") == "studio-unit", "incomplete_verifier_profile",
         "Candidate review requires the complete Studio profile.")
    need(isinstance(order, dict), "invalid_work_order", "Invalid work order.")
    need(is_digest(order.get("packet_sha256")) and is_digest(capsule.get("work_order_sha256")),
         "unverified_launch_anchors", "Invalid or missing order or capsule evidence anchors.",
         missing=[name for name, obj in (("packet_sha256", order), ("work_order_sha256", capsule))
                  if obj.get(name) is None])
    try:
        intake = verify_packet(packet, order["packet_sha256"])
    except InvalidPacket:
        raise ReviewBlocked("unverified_intake_provenance", "Could not verify the anchored intake packet.") from None
    try:
        scope = check(repo, packet, order, capsule["work_order_sha256"])
        expected = prepare(repo, packet, order, capsule["work_order_sha256"],
                           capsule.get("image_id"), capsule["profile"])
        snapshot = snapshot_digest(snapshot_entries(repo, scope))
    except (OSError, ValueError):
        raise ReviewBlocked("unverified_candidate_provenance",
                            "Could not verify current work-order scope or the approved snapshot.") from None
    need(expected["capsule"] == capsule and scope["candidate_sha256"] == capsule.get("candidate_sha256"),
         "scope_or_capsule_changed", "The candidate or verification policy changed after approval.")
    return policy, intake, scope, snapshot


def reserve(ledger, request_id, receipt_for, capsule, snapshot, approved_capsule_digest):
    ledger.db.executescript(SCHEMA)
    with ledger.transaction():
        prior = ledger.db.execute("SELECT * FROM bound_review_runs WHERE request_id=?",
                                  (request_id,)).fetchone()
        if prior is None:
            # Do not run if the audit chain is already inconsistent.
            ledger.verify()
            ledger.db.execute("INSERT INTO bound_review_runs(request_id,state) VALUES (?,'running')",
                              (request_id,))
            return None
        need(prior["state"] == "finished", "review_reconciliation_required",
             "Verification outcome is unknown or in progress; reconcile before any new attempt.")
        result = json.loads(prior["result"])
        require(fingerprint(result) == prior["result_sha256"], "Stored handoff does not match its digest.")
        ledger.verify()
        audit = ledger.db.execute("SELECT * FROM shared_gate_audit WHERE request_id=?", (request_id,)).fetchone()
        require(audit is not None, "Stored handoff is missing its audit receipt.")
        bundle, proof = result["audit"], result["verification"]
        if proof is not None:
            output = runner_check(proof, capsule, snapshot, approved_capsule_digest)
            require(output[2] is not None, "Stored output does not match current approved provenance.")
        else:
            output = (False, bundle["receipt"]["checks"][2]["reason"], None,
                      bundle["receipt"]["checks"][2]["missing_evidence"])
            require(valid_no_proof(output), "Stored blocked outcome is inconsistent.")
        receipt = receipt_for(*output)
        expected_audit = {"receipt": receipt, "receipt_sha256": fingerprint(receipt), "audit_sequence": audit["seq"],
                          "audit_recorded_at": audit["recorded_at"], "audit_chain_sha256": audit["chain_sha256"]}
        require(result == result_for(request_id, *output[:3], expected_audit)
                and audit["receipt"] == encode(receipt) and audit["receipt_sha256"] == fingerprint(receipt),
                "Stored handoff contains inconsistent authority or evidence.")
        return result


def valid_no_proof(output):
    _, reason, _, missing = output
    if reason in ("missing_verifier_result", "verification_unavailable"):
        return missing == ["isolated_suite_result"]
    if reason == "missing_verifier_fields":
        return (isinstance(missing, list) and bool(missing)
                and all(isinstance(field, str) and field in PROOF_FIELDS for field in missing)
                and missing == sorted(set(missing)))
    return reason in ("unbound_verifier_result", "verifier_snapshot_mismatch", "verification_expired") and missing == []


def runner_check(observed, capsule, snapshot, approved_capsule_digest):
    """Validate the in-process observation against the independently derived manifest."""
    if observed is None:
        return False, "missing_verifier_result", None, ["isolated_suite_result"]
    if isinstance(observed, dict):
        missing = sorted(key for key in PROOF_FIELDS if observed.get(key) is None)
        if missing:
            return False, "missing_verifier_fields", None, missing
    bound = (
        isinstance(observed, dict) and observed["capsule_sha256"] == approved_capsule_digest
        and observed["candidate_sha256"] == capsule["candidate_sha256"]
        and observed["image_id"] == capsule["image_id"]
        and observed["profile"] == capsule["profile"]
        and observed["runtime"] == "local_docker_only"
        and observed["release_authorized"] is False
        and is_digest(observed["snapshot_sha256"]) and is_digest(observed["output_sha256"])
        and type(observed["exit_code"]) is int and type(observed["test_suite_passed"]) is bool
        and (observed["status"], observed["exit_code"] == 0, observed["test_suite_passed"])
        in (("verification_passed", True, True), ("verification_failed", False, False))
    )
    if not bound:
        return False, "unbound_verifier_result", None, []
    if observed["snapshot_sha256"] != snapshot:
        return False, "verifier_snapshot_mismatch", None, []
    proof = {key: observed[key] for key in PROOF_FIELDS}
    passed = proof["test_suite_passed"]
    return passed, "isolated_suite_passed" if passed else "isolated_suite_failed", proof, []


def result_for(request_id, passed, reason, proof, audit):
    return {
        "status": "ready_for_owner_review" if passed else "verification_blocked",
        "reason": "separate_human_precedent_required" if passed else reason,
        "request_id": request_id, "verification": proof, "audit": audit,
        "authorized": False, "release_authorized": False,
    }


def review_handoff(repo, packet, order, capsule, approved_capsule_digest, expected_policy_digest, ledger):
    policy, intake, scope, snapshot = verify_launch_inputs(
        repo, packet, order, capsule, approved_capsule_digest, expected_policy_digest)
    request_id = fingerprint(["studio-bound-review", approved_capsule_digest, expected_policy_digest])

    def receipt_for(passed, reason, proof, missing):
        controls = [
            (True, "anchored_intake_verified", fingerprint(intake), []),
            (True, "approved_scope_matches", fingerprint(scope), []),
            (passed, reason, fingerprint(proof) if proof is not None else None, missing),
            (False, "separate_human_precedent_required", None, ["owner_approved_precedent"]),
        ]
        checks = [
            {"gate_id": gate["gate_id"], "layer": gate["layer"], "passed": ok, "reason": code,
             "required_source": gate["required_issuer"],
             "verified_source": gate["required_issuer"] if artifact else None,
             "missing_evidence": absent, **({"artifact_sha256": artifact} if artifact else {})}
            for gate, (ok, code, artifact, absent) in zip(policy["gates"], controls, strict=True)
        ]
        return {
            "request_id": request_id, "mode": policy["mode"], "operation": policy["operation"],
            "policy_version": policy["version"], "policy_sha256": expected_policy_digest,
            "subject_sha256": intake["packet_sha256"], "candidate_sha256": scope["candidate_sha256"],
            "capsule_sha256": approved_capsule_digest, "expected_snapshot_sha256": snapshot, "decision": "denied",
            "reason": "separate_human_precedent_required" if passed else reason,
            "checks": checks, "authorized": False, "release_authorized": False,
        }

    try:
        prior = reserve(ledger, request_id, receipt_for, capsule, snapshot, approved_capsule_digest)
    except ReviewBlocked:
        raise
    except (GateError, sqlite3.Error, OSError, ValueError, TypeError, KeyError, IndexError):
        raise ReviewBlocked("audit_provenance_unverified",
                            "Audit evidence could not be verified; do not rerun without reconciliation.") from None
    if prior is not None:
        return {**prior, "reused_recorded_verification": True}

    identity = AttemptIdentity(request_id, approved_capsule_digest)
    scratch = None
    try:
        scratch = AttemptScratch(identity, snapshot, capsule["expires_at"], now=time.time())
        observed = run(repo, packet, order, capsule, approved_capsule_digest)
        output = runner_check(observed, capsule, scratch.take(identity, now=time.time()), approved_capsule_digest)
    except MemoryBlocked as exc:
        if exc.reason != "scratch_expired":
            raise ReviewBlocked("review_reconciliation_required",
                                "Attempt scratch could not be verified; reconcile before retrying.",
                                missing=exc.missing_evidence) from None
        output = (False, "verification_expired", None, [])
    except (RunnerError, WorkOrderError, InvalidPacket, OSError):
        output = (False, "verification_unavailable", None, ["isolated_suite_result"])
    except Exception:
        raise ReviewBlocked("review_reconciliation_required",
                            "Verifier stopped without a confirmed outcome; reconcile before any new attempt.",
                            missing=["isolated_suite_result"]) from None
    finally:
        if scratch is not None:
            scratch.close()

    receipt = receipt_for(*output)
    try:
        with ledger.transaction():
            ledger.verify()
            audit = ledger._record(receipt)
            result = result_for(request_id, *output[:3], audit)
            row = ledger.db.execute(
                "UPDATE bound_review_runs SET state='finished',result=?,result_sha256=? "
                "WHERE request_id=? AND state='running'", (encode(result), fingerprint(result), request_id)
            )
            require(row.rowcount == 1, "Verification reservation changed before recording.")
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError):
        raise ReviewBlocked("audit_recording_failed",
                            "Could not record the verification outcome; reconcile before any new attempt.",
                            missing=["committed_audit_receipt"]) from None
    return {**result, "reused_recorded_verification": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("order", type=Path)
    parser.add_argument("capsule", type=Path)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--approved-capsule-digest", required=True)
    parser.add_argument("--review-policy-digest", required=True)
    args = parser.parse_args(argv)
    ledger = None
    try:
        paths = {"packet": args.packet, "work_order": args.order, "capsule": args.capsule}
        captured, missing, unreadable = {}, [], []
        for label, path in paths.items():
            try:
                captured[label] = load_packet(path)
            except FileNotFoundError:
                missing.append(label)
            except (InvalidPacket, OSError, ValueError, RecursionError):
                unreadable.append(label)
        if unreadable or missing:
            names = ", ".join(unreadable)
            detail = (f"Unreadable or invalid review inputs: {names}." if names
                      else "Required review input files are missing.")
            raise ReviewBlocked("unreadable_review_inputs" if unreadable else "missing_review_evidence",
                                detail, missing=missing)
        packet, order, capsule = (captured[name] for name in paths)
        need(isinstance(order, dict) and isinstance(capsule, dict),
             "invalid_launch_envelopes", "Invalid review input envelope.")
        try:
            ledger = AuditLedger(args.ledger)
        except (GateError, OSError, sqlite3.Error):
            raise ReviewBlocked("audit_unavailable", "The audit ledger is unavailable.",
                                missing=["audit_ledger"]) from None
        result = review_handoff(args.repo, packet, order.get("work_order"), capsule.get("capsule"),
                                args.approved_capsule_digest, args.review_policy_digest, ledger)
    except ReviewBlocked as exc:
        result = exc.outcome()
    except (GateError, RunnerError, WorkOrderError, InvalidPacket, OSError, sqlite3.Error, ValueError, RecursionError):
        result = ReviewBlocked("review_evidence_unverifiable",
                               "Local review evidence could not be verified.").outcome()
    finally:
        if ledger is not None:
            ledger.close()
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "ready_for_owner_review" else 1



if __name__ == "__main__":
    raise SystemExit(main())
