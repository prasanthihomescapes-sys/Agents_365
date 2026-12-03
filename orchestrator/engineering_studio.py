"""Local coordination for Engineering Studio. No external execution adapters."""
import copy
import json
from pathlib import Path
from threading import RLock

from jsonschema import validate

from coding_pilot import Pilot, ROLES as PILOT_ROLES
from core import Orchestrator, encode, fingerprint
from engineering_roles import (
    CATALOG, FIXTURE, GATES, INTAKE, ROLE_SETS, VERSION, grade, studio_registry,
)

_LOCK = RLock()


def sample_brief():
    return copy.deepcopy(FIXTURE)


def run_fixture(path):
    worker = Pilot(path)
    try:
        for _ in range(len(PILOT_ROLES) + 1):
            result = worker.step()
            if result["status"] != "sealed":
                break
        if result["status"] != "ready_for_owner_review":
            raise RuntimeError("Fixture evidence is incomplete.")
        return result
    finally:
        worker.close()


def evidence(control, role, task, payload, version):
    kind = f"studio.{role}"
    if (task["kind"] != kind or task["agent"] != kind + "@1" or task["mode"] != "static"
            or task["status"] != "review" or json.loads(task["payload"]) != payload
            or not control.output_current(task)):
        raise RuntimeError("Role lineage cannot be verified.")
    db = control.db
    plan = db.execute(
        "SELECT plan,plan_hash FROM attempt_plans WHERE task_id=? AND attempt=?",
        (task["id"], task["attempts"]),
    ).fetchone()
    scored = db.execute(
        "SELECT result FROM attempt_grades WHERE task_id=? AND attempt=?",
        (task["id"], task["attempts"]),
    ).fetchone()
    if not plan or not scored:
        raise RuntimeError("Role plan or grade is missing.")
    frozen, score = json.loads(plan["plan"]), json.loads(scored["result"])
    contract = control.registry.entries[task["agent"]][0]
    result = json.loads(task["output"])
    validate(result, contract.output_schema)
    if (fingerprint(frozen) != plan["plan_hash"]
            or frozen["contract_hash"] != fingerprint(contract.manifest())
            or frozen["input_hash"] != fingerprint([kind, payload])
            or frozen["steps"] != ["execute"] or frozen["effects"] != ["draft"]
            or score != json.loads(task["evaluation"]) or score["passed"] is not True
            or not grade(role, payload, result)["passed"]):
        raise RuntimeError("Role evidence cannot be verified.")
    events = [json.loads(row[0]) for row in db.execute(
        "SELECT details FROM events WHERE event='operation' ORDER BY id"
    )]
    trace = [[e["step"], e["phase"]] for e in events
             if e["task"] == task["id"] and e["attempt"] == task["attempts"]]
    if trace != [["execute", "started"], ["execute", "completed"]]:
        raise RuntimeError("Role execution trace does not match its frozen plan.")
    return {
        "task": task["id"], "attempt": task["attempts"], "role": role, "contract": task["agent"],
        "rule_version": version, "plan_digest": plan["plan_hash"], "grade_digest": fingerprint(score),
        "input_digest": fingerprint(payload), "output_digest": fingerprint(result),
        "prior_receipts": payload["previous"], "result": result,
    }


def run_studio(root, request, *, sample=False, version=VERSION):
    """Ingest only validated text. Restricted briefs and unofficial fixture claims fail closed."""
    validate(request, INTAKE)
    if type(sample) is not bool or (sample and request != FIXTURE):
        raise ValueError("Only the built-in brief may request synthetic code execution.")
    if version not in ROLE_SETS:
        raise ValueError("Unknown Studio role roster.")
    job = fingerprint([version, request, sample])
    directory = Path(root) / job
    with _LOCK:
        control = Orchestrator(directory / "studio.sqlite", "engineering-studio", studio_registry(version))
        try:
            return drive(control, directory, job, request, sample, version)
        finally:
            control.db.close()


def drive(control, directory, job, request, sample, version):
    control.db.executescript("""
    CREATE TABLE IF NOT EXISTS studio_receipts (
        role TEXT PRIMARY KEY, task_id INTEGER UNIQUE NOT NULL REFERENCES tasks(id),
        digest TEXT NOT NULL, receipt TEXT NOT NULL
    );
    CREATE TRIGGER IF NOT EXISTS studio_receipt_no_update BEFORE UPDATE ON studio_receipts
    BEGIN SELECT RAISE(ABORT,'immutable studio receipt'); END;
    CREATE TRIGGER IF NOT EXISTS studio_receipt_no_delete BEFORE DELETE ON studio_receipts
    BEGIN SELECT RAISE(ABORT,'immutable studio receipt'); END;
    """)
    fixture, fixture_digest, previous, results = None, None, [], []
    for role in ROLE_SETS[version]:
        if role == "build" and sample:
            fixture = run_fixture(directory / "coding-fixture.sqlite")
            fixture_digest = fingerprint(fixture)
        payload = {"job": job, "request": request, "sample": sample, "fixture_digest": fixture_digest,
                   "previous": previous.copy()}
        existing = control.db.execute("SELECT * FROM studio_receipts WHERE role=?", (role,)).fetchone()
        if existing:
            sealed = evidence(control, role, control.get(existing["task_id"]), payload, version)
            if fingerprint(sealed) != existing["digest"] or encode(sealed) != existing["receipt"]:
                raise RuntimeError("Sealed role evidence changed.")
            digest = existing["digest"]
        else:
            task_id = control.submit(f"studio.{role}", payload, f"{job}:{role}")
            if control.db.execute("SELECT 1 FROM tasks WHERE id != ? AND status IN ('running','queued')",
                                  (task_id,)).fetchone():
                raise RuntimeError("Unexpected pending task in this job.")
            for _ in range(2):
                state = control.get(task_id)["status"]
                if state not in ("queued", "running"):
                    break
                if control.run_one() != task_id:
                    break
            task = control.get(task_id)
            if task["status"] != "review":
                return dict(job_id=job, status="workflow_blocked", phase=role, request=request,
                            roles=results, fixture=None, release_authorized=False,
                            approval_gates=list(GATES))
            with control.tx():
                sealed = evidence(control, role, control.get(task_id), payload, version)
                digest = fingerprint(sealed)
                control.db.execute("INSERT INTO studio_receipts VALUES (?,?,?,?)",
                                   (role, task_id, digest, encode(sealed)))
                control.event("studio_role_sealed", task=task_id, role=role, receipt_sha256=digest)
        previous.append(digest)
        results.append({"name": CATALOG[role], "receipt_sha256": digest, "evidence": sealed})
    return dict(
        job_id=job, status="fixture_ready_for_owner_review" if sample else "planning_ready_for_owner_review",
        request=request, roles=results, fixture=fixture, fixture_digest=fixture_digest,
        release_authorized=False, approval_gates=list(GATES),
    )
