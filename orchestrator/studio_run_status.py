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

from core import Orchestrator, encode, fingerprint
from engineering_roles import FIXTURE, INTAKE, ROLE_SETS, studio_registry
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
            return snapshot(db, job_id, time.time())
    except Unverified:
        return result("unverifiable", "inconsistent_job_evidence")
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RuntimeError, ValidationError):
        return result("unverifiable", "required_evidence_unavailable")


def identity(payload, job_id):
    require(isinstance(payload, dict) and set(payload) ==
            {"job", "request", "sample", "fixture_digest", "previous"})
    validate(payload["request"], INTAKE)
    require(payload["job"] == job_id and type(payload["sample"]) is bool
            and (not payload["sample"] or payload["request"] == FIXTURE))
    versions = [v for v in ROLE_SETS if fingerprint([v, payload["request"], payload["sample"]]) == job_id]
    require(len(versions) == 1)
    return versions[0]


def snapshot(db, job_id, now):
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
            return result(state, reason, sealed=sealed, active=role, count=len(roles))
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
        return result("roles_verified", "all_role_receipts_verified", sealed=sealed, count=len(roles))
    return result("waiting_for_evidence", "next_role_not_recorded", sealed=sealed,
                  active=roles[len(sealed)], count=len(roles))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Existing local Studio data directory")
    parser.add_argument("--job", required=True, help="Full 64-character Studio job ID")
    args = parser.parse_args(argv)
    report = status(args.root, args.job)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "roles_verified" else 2


if __name__ == "__main__":
    raise SystemExit(main())
