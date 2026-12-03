"""Single-run, synthetic coding workflow using the existing Agents_365 runtime."""
import argparse
import ast
import hashlib
import json
import operator
from difflib import unified_diff
from pathlib import Path

from jsonschema import ValidationError, validate

from core import Contract, Orchestrator, Registry, encode, fingerprint

ROLES = ("triage", "plan", "build", "verify")
RUN = "synthetic-invoice-v1"
PATH = "invoice.py"
SOURCE = "def line_total(units, unit_cents):\n    return units + unit_cents\n"
ISSUE = "Invoice line totals must multiply unit count by unit price in cents."
SOURCE_HASH = hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
DIGEST = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
RUBRIC = "synthetic-coding-1"


def schema(**fields):
    return {
        "type": "object", "properties": fields, "required": list(fields),
        "additionalProperties": False,
    }


INPUT = schema(
    source_sha256=DIGEST,
    upstream={"type": "array", "maxItems": 3, "items": schema(
        role={"enum": list(ROLES)}, receipt_sha256=DIGEST, output={"type": "object"},
    )},
)
OUTPUTS = {
    "triage": schema(issue={"const": ISSUE}, path={"const": PATH}),
    "plan": schema(path={"const": PATH}, effect={"const": "draft_patch"},
                   check={"const": "invoice_line_total"}),
    "build": schema(patch={"type": "string", "minLength": 1, "maxLength": 1000},
                    patch_sha256=DIGEST),
    "verify": schema(patch_sha256=DIGEST,
                     cases={"type": "array", "minItems": 3, "maxItems": 3,
                            "items": schema(units={"type": "integer"}, unit_cents={"type": "integer"},
                                            expected={"type": "integer"}, actual={"type": "integer"})}),
}


def inputs_for(role, payload):
    if payload["source_sha256"] != SOURCE_HASH:
        raise ValueError("Unexpected fixture source")
    index = ROLES.index(role)
    upstream = payload["upstream"]
    if [entry["role"] for entry in upstream] != list(ROLES[:index]):
        raise ValueError("Unexpected upstream order")
    return {entry["role"]: entry["output"] for entry in upstream}


def triage(payload):
    inputs_for("triage", payload)
    return {"issue": ISSUE, "path": PATH}


def plan(payload):
    upstream = inputs_for("plan", payload)
    if upstream["triage"] != {"issue": ISSUE, "path": PATH}:
        raise ValueError("Unexpected triage")
    return {"path": PATH, "effect": "draft_patch", "check": "invoice_line_total"}


def build(payload):
    upstream = inputs_for("build", payload)
    if upstream["plan"] != {"path": PATH, "effect": "draft_patch", "check": "invoice_line_total"}:
        raise ValueError("Unexpected plan")
    revised = SOURCE.replace("units + unit_cents", "units * unit_cents")
    patch = "".join(unified_diff(
        SOURCE.splitlines(keepends=True), revised.splitlines(keepends=True),
        fromfile="a/" + PATH, tofile="b/" + PATH,
    ))
    return {"patch": patch, "patch_sha256": hashlib.sha256(patch.encode("utf-8")).hexdigest()}


def verify_draft(draft):
    """Check the entire one-hunk patch, then interpret only an allowed AST expression."""
    patch = draft["patch"]
    if hashlib.sha256(patch.encode("utf-8")).hexdigest() != draft["patch_sha256"]:
        raise ValueError("Patch digest mismatch")
    lines = patch.splitlines(keepends=True)
    source_lines = SOURCE.splitlines(keepends=True)
    if (len(lines) != 6 or lines[:3] != ["--- a/invoice.py\n", "+++ b/invoice.py\n", "@@ -1,2 +1,2 @@\n"]
            or lines[3] != " " + source_lines[0] or lines[4] != "-" + source_lines[1]
            or not lines[5].startswith("+    return ") or not lines[5].endswith("\n")):
        raise ValueError("Patch scope does not match frozen source")
    expr = ast.parse(lines[5][len("+    return "):].strip(), mode="eval").body
    if (not isinstance(expr, ast.BinOp) or type(expr.op) not in (ast.Add, ast.Mult)
            or not isinstance(expr.left, ast.Name) or expr.left.id != "units"
            or not isinstance(expr.right, ast.Name) or expr.right.id != "unit_cents"):
        raise ValueError("Unexpected fixture expression")
    op = {ast.Add: operator.add, ast.Mult: operator.mul}[type(expr.op)]
    cases = [
        {"units": u, "unit_cents": p, "expected": expected, "actual": op(u, p)}
        for u, p, expected in [(3, 125, 375), (0, 125, 0), (2, 0, 0)]
    ]
    if any(row["actual"] != row["expected"] for row in cases):
        raise ValueError("Invoice checks failed")
    return {"patch_sha256": draft["patch_sha256"], "cases": cases}


def verify(payload):
    return verify_draft(inputs_for("verify", payload)["build"])


def rubric(role, payload, output):
    upstream = inputs_for(role, payload)
    if role == "build":
        # Bind the candidate to exact bytes; behavior is graded by the next role.
        passed = hashlib.sha256(output["patch"].encode("utf-8")).hexdigest() == output["patch_sha256"]
    elif role == "verify":
        expected_cases = [(3, 125, 375), (0, 125, 0), (2, 0, 0)]
        passed = (output["patch_sha256"] == upstream["build"]["patch_sha256"]
                  and [(r["units"], r["unit_cents"], r["expected"]) for r in output["cases"]] == expected_cases
                  and all(r["actual"] == r["expected"] for r in output["cases"])
                  and verify_draft(upstream["build"]) == output)
    else:
        passed = True  # closed output schema contains the exact acceptance values
    return {"passed": passed}


def registry():
    result = Registry()
    for role, handler in zip(ROLES, (triage, plan, build, verify)):
        kind = "coding-pilot." + role
        result.register(
            Contract(kind, "1", (kind,), INPUT, OUTPUTS[role], RUBRIC,
                     "fixture contract and independent check pass", max_seconds=5, max_attempts=2),
            handler, lambda payload, output, role=role: rubric(role, payload, output),
        )
    return result


class Pilot:
    def __init__(self, db):
        self.o = Orchestrator(db, RUN, registry())
        self.o.db.executescript("""
        CREATE TABLE IF NOT EXISTS coding_receipts (
            role TEXT PRIMARY KEY, task_id INTEGER UNIQUE NOT NULL REFERENCES tasks(id),
            digest TEXT NOT NULL, receipt TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS coding_receipt_no_update BEFORE UPDATE ON coding_receipts
        BEGIN SELECT RAISE(ABORT, 'immutable coding receipt'); END;
        CREATE TRIGGER IF NOT EXISTS coding_receipt_no_delete BEFORE DELETE ON coding_receipts
        BEGIN SELECT RAISE(ABORT, 'immutable coding receipt'); END;
        """)

    def close(self):
        self.o.db.close()

    def evidence(self, role, task, payload):
        store = self.o.db
        if (task["kind"] != "coding-pilot." + role or task["status"] != "review"
                or task["agent"] != task["kind"] + "@1" or task["mode"] != "static"
                or json.loads(task["payload"]) != payload or not self.o.output_current(task)):
            raise ValueError("Task state or lineage invalid")
        plan_row = store.execute(
            "SELECT plan_hash,plan FROM attempt_plans WHERE task_id=? AND attempt=?",
            (task["id"], task["attempts"]),
        ).fetchone()
        grade_row = store.execute(
            "SELECT result FROM attempt_grades WHERE task_id=? AND attempt=?",
            (task["id"], task["attempts"]),
        ).fetchone()
        if not plan_row or not grade_row:
            raise ValueError("Attempt evidence absent")
        frozen, grade, output = (json.loads(plan_row["plan"]), json.loads(grade_row["result"]),
                                 json.loads(task["output"]))
        contract = self.o.registry.entries[task["agent"]][0]
        if (fingerprint(frozen) != plan_row["plan_hash"]
                or frozen["contract_hash"] != fingerprint(contract.manifest())
                or frozen["input_hash"] != fingerprint([task["kind"], payload])
                or frozen["steps"] != ["execute"] or frozen["effects"] != ["draft"]
                or frozen["rubric_version"] != RUBRIC
                or grade != json.loads(task["evaluation"])
                or grade["checks"] != dict(plan_conformance=True, output_schema=True, rubric=True)
                or grade["passed"] is not True
                or not rubric(role, payload, output)["passed"]):
            raise ValueError("Plan or grade does not qualify")
        # Re-check schema because baseline task rows are mutable on disk.
        try:
            validate(output, contract.output_schema)
        except ValidationError:
            raise ValueError("Recorded output violates its contract") from None
        events = [json.loads(row[0]) for row in store.execute(
            "SELECT details FROM events WHERE event='operation' ORDER BY id"
        )]
        trace = [[e["step"], e["phase"]] for e in events
                 if e["task"] == task["id"] and e["attempt"] == task["attempts"]]
        if trace != [["execute", "started"], ["execute", "completed"]]:
            raise ValueError("Execution trace does not match plan")
        return {"role": role, "task_id": task["id"], "attempt": task["attempts"],
                "action_id": RUN + ":" + role, "contract": task["agent"], "rubric": RUBRIC,
                "source_sha256": SOURCE_HASH, "plan_sha256": plan_row["plan_hash"],
                "upstream_receipts": [entry["receipt_sha256"] for entry in payload["upstream"]],
                "grade_sha256": fingerprint(grade), "trace": trace,
                "output_sha256": fingerprint(output), "output": output}

    def step(self):
        """Advance at most one role. All roles remain drafts, not owner approvals."""
        upstream = []
        for role in ROLES:
            payload = {"source_sha256": SOURCE_HASH, "upstream": upstream}
            receipt = self.o.db.execute("SELECT * FROM coding_receipts WHERE role=?", (role,)).fetchone()
            if receipt:
                current = self.evidence(role, self.o.get(receipt["task_id"]), payload)
                if encode(current) != receipt["receipt"] or fingerprint(current) != receipt["digest"]:
                    raise ValueError("Sealed evidence changed")
                upstream.append({"role": role, "receipt_sha256": receipt["digest"],
                                 "output": current["output"]})
                continue
            task_id = self.o.submit("coding-pilot." + role, payload, RUN + ":" + role)
            task = self.o.get(task_id)
            if task["status"] in ("queued", "running"):
                other = self.o.db.execute(
                    "SELECT 1 FROM tasks WHERE id != ? AND status IN ('queued','running')",
                    (task_id,),
                ).fetchone()
                if other:
                    raise RuntimeError("Unexpected queued task in dedicated pilot store")
                claimed = self.o.run_one()
                if claimed is not None and claimed != task_id:
                    raise RuntimeError("Unexpected task in dedicated pilot store")
                task = self.o.get(task_id)
            if task["status"] in ("queued", "running"):
                return {"status": "waiting", "role": role, "attempt": task["attempts"]}
            if task["status"] != "review":
                return {"status": "blocked", "role": role, "attempt": task["attempts"]}
            with self.o.tx():
                current = self.evidence(role, self.o.get(task_id), payload)
                digest = fingerprint(current)
                self.o.db.execute("INSERT INTO coding_receipts VALUES (?,?,?,?)",
                                  (role, task_id, digest, encode(current)))
                self.o.event("coding_receipt_sealed", task=task_id, role=role,
                             action_id=current["action_id"], receipt_sha256=digest)
            return {"status": "sealed", "role": role, "receipt_sha256": digest}
        draft, verification = upstream[2]["output"], upstream[3]["output"]
        return {"status": "ready_for_owner_review", "issue": ISSUE,
                "source_sha256": SOURCE_HASH, "patch": draft["patch"],
                "patch_sha256": draft["patch_sha256"], "checks": verification["cases"],
                "receipts": {entry["role"]: entry["receipt_sha256"] for entry in upstream}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path, help="Dedicated local pilot SQLite file")
    args = parser.parse_args()
    pilot = Pilot(args.db)
    try:
        for _ in range(len(ROLES) + 1):
            result = pilot.step()
            if result["status"] != "sealed":
                break
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "ready_for_owner_review" else 1
    finally:
        pilot.close()


if __name__ == "__main__":
    raise SystemExit(main())
