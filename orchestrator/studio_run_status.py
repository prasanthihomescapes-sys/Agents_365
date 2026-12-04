"""Read a redacted Studio status snapshot. Never start, resume, or approve a job."""
import argparse
from contextlib import closing
import json
import math
from pathlib import Path
import re
import sqlite3
import time

from jsonschema import ValidationError, validate

from core import POLICY_VERSION, Orchestrator, encode, fingerprint
from engineering_roles import FIXTURE, ROLE_SETS, intake_schema, studio_registry
from engineering_studio import evidence

JOB = re.compile(r"[0-9a-f]{64}")
DB_NAME = "studio.sqlite"


class Unverified(ValueError):
    pass


class ReceiptReader:
    # Reuse writer verification logic without constructing an Orchestrator
    # (its constructor opens a writable DB, runs migrations, and tunes WAL).
    get = Orchestrator.get
    output_current = Orchestrator.output_current
    adapter_generation = Orchestrator.adapter_generation

    def __init__(self, db, version):
        self.db = db
        self.registry = studio_registry(version)


def require(condition):
    if not condition:
        raise Unverified("inconsistent_job_evidence")


def result(state, reason, *, sealed=(), active=None, count=None):
    return {"status": state, "reason": reason, "verified_roles": list(sealed),
            "active_role": active, "expected_role_count": count, "release_authorized": False}


def status(root, job_id):
    return read_snapshot(root, job_id, include_recovery=False)


def review_snapshot(root, job_id):
    """Internal Studio view: include ordered receipt pins only for a verified run."""
    return read_snapshot(root, job_id, include_recovery=False, include_receipts=True)


def read_snapshot(root, job_id, *, include_recovery, include_receipts=False):
    if not isinstance(job_id, str) or not JOB.fullmatch(job_id):
        return result("unverifiable", "invalid_job_id")
    try:
        directory = Path(root).resolve() / job_id
        path = directory / DB_NAME
        related = [directory, path, directory / (DB_NAME + "-wal"), directory / (DB_NAME + "-shm")]
        if any(x.is_symlink() for x in related):
            return result("unverifiable", "unsafe_job_storage")
        if not path.exists():
            return result("not_observed", "job_database_missing")
        if not path.is_file():
            return result("unverifiable", "unsafe_job_storage")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            return snapshot(db, job_id, time.time(), include_recovery=include_recovery,
                            include_receipts=include_receipts)
    except Unverified:
        return result("unverifiable", "inconsistent_job_evidence")
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RuntimeError, ValidationError):
        return result("unverifiable", "required_evidence_unavailable")


def identity(payload, job_id):
    require(isinstance(payload, dict) and set(payload) ==
            {"job", "request", "sample", "fixture_digest", "previous"})
    require(payload["job"] == job_id and type(payload["sample"]) is bool
            and (not payload["sample"] or payload["request"] == FIXTURE))
    versions = [v for v in ROLE_SETS if fingerprint([v, payload["request"], payload["sample"]]) == job_id]
    require(len(versions) == 1)
    validate(payload["request"], intake_schema(versions[0]))
    return versions[0]


def snapshot(db, job_id, now, *, include_recovery=False, include_receipts=False):
    local = db.execute("SELECT slot,client FROM identity LIMIT 2").fetchall()
    require([tuple(row) for row in local] == [(1, "engineering-studio")])
    limit = max(map(len, ROLE_SETS.values())) + 1
    tasks = db.execute("SELECT * FROM tasks ORDER BY id LIMIT ?", (limit,)).fetchall()
    receipts = db.execute("SELECT * FROM studio_receipts LIMIT ?", (limit,)).fetchall()
    if not tasks and not receipts:
        return result("not_observed", "no_role_task_recorded")
    require(tasks and len(receipts) <= len(tasks))
    version = identity(json.loads(tasks[0]["payload"]), job_id)
    roles, sealed, pins = ROLE_SETS[version], [], []
    require(len(tasks) <= len(roles) and len(tasks) <= len(receipts) + 1)
    by_role = {row["role"]: row for row in receipts}
    require(len(by_role) == len(receipts) and set(by_role) == set(roles[:len(receipts)]))
    verifier = ReceiptReader(db, version)
    for role, task in zip(roles, tasks):
        payload = json.loads(task["payload"])
        require(identity(payload, job_id) == version and payload["previous"] == pins
                and task["idem"] == f"{job_id}:{role}" and task["kind"] == f"studio.{role}"
                and task["input_hash"] == fingerprint([task["kind"], payload]))
        if role not in by_role:
            state, expires = task["status"], task["expires"]
            if state == "running":
                require(type(expires) in (float, int) and math.isfinite(expires)
                        and isinstance(task["lease"], str) and bool(task["lease"])
                        and type(task["attempts"]) is int and task["attempts"] > 0)
                state, reason = (("running", "lease_current") if expires > now
                                 else ("interrupted", "lease_expired"))
            elif state == "queued":
                reason = "task_waiting_for_worker"
            elif state in ("failed", "blocked"):
                reason = "role_did_not_complete"
            elif state == "review":
                state, reason = "unverified", "role_receipt_missing"
            else:
                raise Unverified()
            view = result(state, reason, sealed=sealed, active=role, count=len(roles))
            if include_recovery and state not in ("running",) and not (state == "queued" and task["attempts"] == 0):
                view["recovery"] = inspect_attempt(view, verifier, role, dict(task), payload, version)
            return view
        row = by_role[role]
        require(row["task_id"] == task["id"])
        try:
            checked = evidence(verifier, role, dict(task), payload, version)
        except RuntimeError:
            raise Unverified() from None
        require(encode(checked) == row["receipt"] and fingerprint(checked) == row["digest"])
        sealed.append(role)
        pins.append(row["digest"])
    if len(sealed) == len(roles):
        view = result("roles_verified", "all_role_receipts_verified", sealed=sealed, count=len(roles))
        if include_receipts:
            view.update({"job_id": job_id, "role_receipt_sha256": pins})
        return view
    return result("waiting_for_evidence", "next_role_not_recorded", sealed=sealed,
                  active=roles[len(sealed)], count=len(roles))


def recommendation(disposition, *, missing=(), observed=(), attempt=None):
    return {"disposition": disposition, "missing_evidence": list(missing),
            "verified_operation_phases": list(observed), "attempt": attempt}


def inspect_attempt(view, verifier, role, task, payload, version):
    attempt = task["attempts"]
    base_missing = ["sealed_role_receipt"]
    if type(attempt) is not int or attempt < 1:
        return recommendation("hold_for_missing_evidence", missing=["attempt_plan", *base_missing])
    key = (task["id"], attempt)
    db = verifier.db
    try:
        plan = db.execute("SELECT * FROM attempt_plans WHERE task_id=? AND attempt=?", key).fetchone()
        if not plan:
            return recommendation("hold_for_missing_evidence", missing=["attempt_plan", *base_missing], attempt=attempt)
        frozen = json.loads(plan["plan"])
        agent = f"studio.{role}@1"
        contract = verifier.registry.entries[agent][0]
        identity = f"engineering-studio/{agent}"
        require(fingerprint(frozen) == plan["plan_hash"] and plan["agent_identity"] == identity
                and frozen["task"] == task["id"] and frozen["attempt"] == attempt
                and frozen["agent_identity"] == identity and frozen["input_hash"] == task["input_hash"]
                and frozen["contract_hash"] == fingerprint(contract.manifest())
                and frozen["rubric_version"] == contract.rubric_version
                and frozen["policy_version"] == POLICY_VERSION
                and attempt <= contract.max_attempts == frozen["max_attempts"]
                and verifier.adapter_generation(agent) == (True, frozen["adapter_generation"])
                and frozen["steps"] == ["execute"] and frozen["effects"] == ["draft"])
        # Scope to this exact task and attempt in the same read transaction.
        recorded = db.execute(
            "SELECT event,details FROM events WHERE event IN ('plan_frozen','operation') "
            "AND json_extract(details,'$.task')=? AND json_extract(details,'$.attempt')=? ORDER BY id LIMIT 5", key
        ).fetchall()
        if not recorded:
            return recommendation("hold_for_missing_evidence", missing=["plan_audit_event", *base_missing], attempt=attempt)
        first = json.loads(recorded[0]["details"])
        require(recorded[0]["event"] == "plan_frozen" and first["plan_hash"] == plan["plan_hash"]
                and first["agent_identity"] == identity)
        phases = []
        for row in recorded[1:]:
            operation = json.loads(row["details"])
            require(row["event"] == "operation" and operation["agent_identity"] == identity
                    and operation["step"] == "execute")
            phases.append(operation["phase"])
        require(phases in ([], ["started"], ["started", "completed"], ["started", "failed"]))
        if view["status"] == "unverified":
            # An existing review-state output can be independently inspected,
            # but no seal is created and no operator action is granted here.
            evidence(verifier, role, task, payload, version)
            return recommendation("manual_review_of_unsealed_draft", missing=base_missing,
                                  observed=phases, attempt=attempt)
        unresolved = (["operation_trace_not_recorded"] if not phases else
                      ["operation_completion_not_recorded"] if phases == ["started"] else [])
        if view["status"] == "interrupted":
            unresolved.append("durable_role_outcome")
        return recommendation("hold_for_reconciliation", missing=[*unresolved, *base_missing],
                              observed=phases, attempt=attempt)
    except (sqlite3.Error, ValueError, KeyError, TypeError, IndexError, AttributeError,
            RuntimeError, ValidationError):
        return recommendation("hold_for_inconsistent_evidence",
                              missing=["verified_attempt_provenance", *base_missing], attempt=attempt)


def recovery_report(root, job_id):
    view = read_snapshot(root, job_id, include_recovery=True)
    recovery = view.pop("recovery", None)
    if recovery is None:
        fallbacks = {
            "roles_verified": ("nothing_to_recover", []),
            "running": ("observe_active_lease", []),
            "queued": ("observe_existing_queue", []),
            "not_observed": ("hold_for_missing_evidence", [view["reason"]]),
            "waiting_for_evidence": ("hold_for_missing_evidence", ["next_role_task"]),
            "unverifiable": ("hold_for_inconsistent_evidence", ["verified_job_provenance"]),
        }
        disposition, missing = fallbacks.get(view["status"], ("hold_for_missing_evidence", [view["reason"]]))
        recovery = recommendation(disposition, missing=missing)
    return {**view, "recovery": {**recovery, "last_verified_role":
                               view["verified_roles"][-1] if view["verified_roles"] else None,
                               "retry_authorized": False, "resume_authorized": False,
                               "dispatch_authorized": False}}

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Existing local Studio data directory")
    parser.add_argument("--job", required=True, help="Full 64-character Studio job ID")
    parser.add_argument("--recovery", action="store_true", help="Show read-only recovery evidence and holds")
    args = parser.parse_args(argv)
    report = recovery_report(args.root, args.job) if args.recovery else status(args.root, args.job)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "roles_verified" else 2


if __name__ == "__main__":
    raise SystemExit(main())
