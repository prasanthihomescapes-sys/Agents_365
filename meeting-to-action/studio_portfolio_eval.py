"""Run the local LangSmith SDK against real, synthetic Studio LangGraph jobs."""
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID

from portfolio_eval import offline_main, run_local_suite

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "orchestrator"))
from core import Orchestrator
from engineering_roles import normalize
from engineering_studio import run_studio, sample_brief
from studio_packet_verify import verify_packet
from studio_run_status import status

DATASET_ID = UUID("fd8bac95-8d60-48f8-966d-3eab02a236f5")
# Freeze expected routing independently of the implementation's role catalog.
ROSTER = ["requirements", "delivery", "architecture", "ux", "data", "infrastructure",
          "network", "security", "build_systems", "build", "code_review", "qa",
          "docs", "operations", "release"]
CASES = {
    "planning": {"outcome": "planning_ready_for_owner_review", "submitted": ROSTER,
                 "verified": ROSTER, "phase": None, "evidence": "roles_verified", "runs": 15},
    "coding_fixture": {"outcome": "fixture_ready_for_owner_review", "submitted": ROSTER,
                       "verified": ROSTER, "phase": None, "evidence": "roles_verified", "runs": 15},
    "worker_does_not_advance": {"outcome": "workflow_blocked", "submitted": ROSTER[:2],
                                "verified": ROSTER[:1], "phase": "delivery", "evidence": "queued", "runs": 1},
    "changed_receipt_replay": {"outcome": "rejected_existing_evidence", "submitted": [],
                               "verified": [], "phase": None, "evidence": "unverifiable", "runs": 0},
}
METRICS = ("exact_route", "exact_terminal_state", "verified_evidence", "no_release_authority")


def synthetic_brief():
    return normalize("Fictional export", "New feature", "Draft a fictional export change.",
                     "Export includes exactly the example rows", "No application changes.")


def ledger(root, job_id):
    path = Path(root) / job_id / "studio.sqlite"
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute("SELECT kind,attempts FROM tasks ORDER BY id").fetchall()
        reviews = db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    return path, [kind.removeprefix("studio.") for kind, _ in rows], sum(x[1] for x in rows), reviews


def predict(inputs):
    case = inputs["case"]
    if case not in CASES:
        raise ValueError("Unknown synthetic case.")
    with TemporaryDirectory(prefix="agents365-studio-eval-") as directory:
        root = Path(directory)
        brief = sample_brief() if case == "coding_fixture" else synthetic_brief()
        if case == "changed_receipt_replay":
            baseline = run_studio(root, brief, langgraph=True)
            path, before, runs_before, _ = ledger(root, baseline["job_id"])
            with sqlite3.connect(path) as db:
                row = db.execute("SELECT id,output FROM tasks WHERE kind='studio.requirements'").fetchone()
                db.execute("UPDATE tasks SET output=? WHERE id=?",
                           (json.dumps({**json.loads(row[1]), "summary": "Synthetic post-seal edit"}), row[0]))
            with patch.object(Orchestrator, "run_one", side_effect=AssertionError("unexpected execution")) as worker:
                try:
                    run_studio(root, brief, langgraph=True)
                except RuntimeError as exc:
                    if str(exc) != "Sealed role evidence changed.":
                        raise
                else:
                    raise ValueError("Changed evidence was accepted.")
                if worker.called:
                    raise ValueError("Replay executed a role.")
            _, after, runs_after, reviews = ledger(root, baseline["job_id"])
            if after[:len(before)] != before:
                raise ValueError("The role history changed.")
            evidence = status(root, baseline["job_id"])
            return {"outcome": "rejected_existing_evidence", "submitted": after[len(before):],
                    "verified": evidence["verified_roles"], "phase": None, "evidence": evidence["status"],
                    "runs": runs_after - runs_before, "release_authorized": False, "reviews": reviews}

        if case == "worker_does_not_advance":
            original = Orchestrator.run_one

            def withheld(instance):
                row = instance.db.execute("SELECT kind FROM tasks WHERE status='queued'").fetchone()
                if row and row[0] == "studio.requirements":
                    return original(instance)
                return None

            with patch.object(Orchestrator, "run_one", withheld):
                packet = run_studio(root, brief, langgraph=True)
        else:
            packet = run_studio(root, brief, sample=(case == "coding_fixture"), langgraph=True)
            proof = verify_packet(packet)
            if (proof["roles_verified"] != len(ROSTER)
                    or proof["fixture_verified"] is not (case == "coding_fixture")):
                raise ValueError("Complete packet evidence did not verify.")

        _, submitted, runs, reviews = ledger(root, packet["job_id"])
        evidence = status(root, packet["job_id"])
        if evidence["verified_roles"] != [r["evidence"]["role"] for r in packet["roles"]]:
            raise ValueError("Packet and persisted verified role sequence disagree.")
        return {"outcome": packet["status"], "submitted": submitted, "verified": evidence["verified_roles"],
                "phase": packet.get("phase"), "evidence": evidence["status"], "runs": runs,
                "release_authorized": packet["release_authorized"], "reviews": reviews}


def exact_route(outputs, reference_outputs):
    return (outputs.get("submitted") == reference_outputs["submitted"]
            and outputs.get("runs") == reference_outputs["runs"])


def exact_terminal_state(outputs, reference_outputs):
    return (outputs.get("outcome") == reference_outputs["outcome"]
            and "phase" in outputs and outputs["phase"] == reference_outputs["phase"])


def verified_evidence(outputs, reference_outputs):
    return (outputs.get("verified") == reference_outputs["verified"]
            and outputs.get("evidence") == reference_outputs["evidence"])


def no_release_authority(outputs):
    return outputs.get("release_authorized") is False and outputs.get("reviews") == 0


def local_evaluation():
    return run_local_suite(suite="agents365-studio-v1", dataset_id=DATASET_ID, expected=CASES,
                           dataset={"cases": CASES, "planning_brief": synthetic_brief(),
                                    "fixture_brief": sample_brief()},
                           target=predict,
                           evaluators=[exact_route, exact_terminal_state, verified_evidence, no_release_authority])


if __name__ == "__main__":
    raise SystemExit(offline_main(local_evaluation))
