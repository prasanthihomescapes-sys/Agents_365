"""Run an end-to-end Studio self-build and fixed checks against an isolated snapshot."""
import argparse
import difflib
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orchestrator"))

from core import fingerprint
from studio_candidate_preview import prepare_record
from studio_team_qa import execute_qa
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_application_gate import ApplicationBlocked, LIVE, REVIEW, VERSION as APPLICATION_VERSION, assess
from studio_builder_handoff import prepare_builder, stage_builder_patch
from studio_memory import MemoryBlocked, approved_knowledge, review_history
from studio_review_handoff import review_handoff
from studio_rollback_rehearsal import SCENARIOS as ROLLBACK_SCENARIOS, VERSION as ROLLBACK_VERSION, exercise
from studio_shared_gates import AuditLedger, BOUND_POLICY_VERSION, policy_document
from studio_simulated_capability import CapabilityBlocked, issue, simulate
from studio_verification_runner import MIN_STUDIO_TESTS, STUDIO_TESTS, prepare
from studio_work_order import REPOSITORY, draft

PATH = "orchestrator/studio_ci_evidence_summary.py"
APPLICATION_CONTRACT = "docs/engineering/agents365-application-contract.json"
VERIFIED_CASES = ["all_verified_for_review", "missing_owner_evidence", "missing_all_evidence",
                  "unexpected_gate_label", "duplicate_gate_label"]
# A coding-assistant-supplied draft. Only staged in the disposable checkout.
DRAFT = '''"""Summarize independent gate outcomes for a local review."""

GATES = ("input", "tool", "output", "policy")


def summarize(verified):
    if (type(verified) is not tuple or any(type(gate) is not str or gate not in GATES for gate in verified)
            or len(set(verified)) != len(verified)):
        return {"state": "blocked_invalid_evidence", "missing": [], "release_authorized": False}
    missing = [gate for gate in GATES if gate not in verified]
    return {"state": "blocked_missing_evidence" if missing else "ready_for_review",
            "missing": missing, "release_authorized": False}
'''


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True, timeout=20).strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def application_report(head, contract, *, context, staged, task_rules, behavior, attempts, handoff, history):
    """Controller adapter: build review receipts only from direct local verified outputs."""
    if (contract["repository"] != REPOSITORY or contract["application"] != "agents365_engineering_studio"
            or contract["acceptance_cases"] != VERIFIED_CASES):
        raise RuntimeError("Application scope or fixed acceptance suite does not match the release contract.")
    app_pin = fingerprint(contract)
    audit = handoff["audit"]
    gate_artifacts = {
        "architecture": fingerprint([context["evidence"]["planning_receipts"], staged["receipt"]["context_sha256"]]),
        "coordination": staged["receipt_sha256"],
        "control": fingerprint([task_rules["capsule_sha256"], attempts, handoff["verification"]["candidate_sha256"]]),
        "governance": audit["receipt_sha256"],
        "application_evals": fingerprint(behavior),
        "observability": fingerprint(history),
        "governed_learning": fingerprint([handoff["verification"], list(STUDIO_TESTS)]),
    }
    now = audit["audit_recorded_at"]
    receipts = {gate: {
        "version": APPLICATION_VERSION, "application": contract["application"], "contract_sha256": app_pin,
        "commit": head, "gate": gate, "issuer": source, "mode": "isolated_review",
        "artifact_sha256": gate_artifacts[gate], "issued_at": now, "expires_at": now + 3600,
        "passed": True, "case_ids": VERIFIED_CASES if gate == "application_evals" else [],
    } for gate, source in REVIEW.items()}
    # In this same trusted controller, retain pins from direct facts, not from a candidate or requester.
    pins = {gate: fingerprint(receipt) for gate, receipt in receipts.items()}
    outcome = assess(contract, app_pin, head, receipts, pins, now=now)
    if (outcome["status"] != "review_ready" or outcome["production_status"] != "blocked"
            or outcome["production_blockers"] != list(LIVE) or outcome["release_authorized"] is not False):
        raise RuntimeError("Application review gates did not hold the separate production boundary.")
    return {"assessment": outcome, "isolated_receipt_pins": pins}


def verify(image_id, base_image, base_id):
    head = git(ROOT, "rev-parse", "HEAD")
    with tempfile.TemporaryDirectory(prefix="agents365-studio-unit-") as temporary:
        root = Path(temporary)
        repo = root / "candidate"
        git(ROOT, "clone", "--quiet", "--local", "--no-hardlinks", str(ROOT), str(repo))
        git(repo, "checkout", "--quiet", "--detach", head)
        git(repo, "remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
        brief = normalize("Summarize Studio review evidence", "Maintenance",
                          "Declare missing or invalid gate evidence without granting release authority.",
                          "Stage only the review-summary helper\nVerify five fixed behavior cases in Docker"
                          "\nRun all required Studio modules offline\nReplay without duplicate effects")
        packet = run_studio(root / "planning", brief)
        work = draft(repo, packet, fingerprint(packet), [PATH], 900)
        approved = work["work_order_sha256"]
        child = prepare_builder(repo, packet, work["work_order"], approved, [PATH])
        delta = "".join(difflib.unified_diff([], DRAFT.splitlines(keepends=True),
                                           fromfile="/dev/null", tofile=f"b/{PATH}"))
        patch = (f"diff --git a/{PATH} b/{PATH}\nnew file mode 100644\n" + delta).encode()
        builder_args = (repo, root / "builder-jobs", packet, work["work_order"], approved,
                        child["contract"], child["contract_sha256"], patch)
        staged = stage_builder_patch(*builder_args)
        replay_staged = stage_builder_patch(*builder_args)
        context = child["contract"]["context"]
        if (set(context["authority"]["allow_paths"]) != {PATH}
                or context["task"]["classification"] != "untrusted_task_data"
                or context["evidence"]["base_source_refs"] != [
                    {"path": PATH, "state": "absent_at_base", "blob_oid": None}]
                or staged["receipt"]["context_sha256"] != child["contract"]["context_sha256"]
                or replay_staged["receipt_sha256"] != staged["receipt_sha256"]
                or replay_staged["reused_staged_candidate"] is not True
                or git(repo, "status", "--porcelain")):
            raise RuntimeError("Builder replay or clean-source boundary did not hold.")
        repo = Path(staged["candidate_path"])
        capsule = prepare(repo, packet, work["work_order"], approved, image_id, "studio-unit")
        if capsule["capsule"]["candidate_sha256"] != staged["receipt"]["candidate_sha256"]:
            raise RuntimeError("The verification capsule does not bind the staged builder artifact.")
        task_rules = prepare(repo, packet, work["work_order"], approved, image_id, "studio-dogfood")
        record = json.loads(prepare_record(packet, work, staged, approved, staged["receipt_sha256"]))
        behavior = execute_qa(record, packet, task_rules["capsule"], task_rules["capsule_sha256"])
        if (behavior["status"] != "verification_passed" or behavior["exit_code"] != 0
                or behavior["profile"] != "studio-dogfood" or behavior["capsule_sha256"] != task_rules["capsule_sha256"]
                or behavior["candidate_sha256"] != capsule["capsule"]["candidate_sha256"]
                or behavior["builder_receipt_sha256"] != staged["receipt_sha256"]
                or behavior["release_authorized"] is not False):
            raise RuntimeError("The five isolated dogfood checks did not pass for the approved candidate.")
        ledger = AuditLedger(root / "review-audit.sqlite")
        try:
            capability_args = (repo, packet, work["work_order"], approved)
            try:
                simulate(*capability_args, None, None, ledger)
            except CapabilityBlocked as exc:
                missing_capability = exc.outcome()
                if missing_capability["missing_evidence"] != ["permit"] or missing_capability["authorized"]:
                    raise RuntimeError("Missing capability was not declared without authorization.") from None
            else:
                raise RuntimeError("Missing capability was accepted.")
            attempts = []
            for attempt in (1, 2):
                permit = issue(*capability_args, scenario="retry_once", attempt=attempt)
                cap_args = (*capability_args, permit["permit"], permit["permit_sha256"], ledger)
                attempts.append(simulate(*cap_args))
            attempt_replay = simulate(*cap_args)
            if ([item["status"] for item in attempts] != ["retryable_no_effect", "simulation_completed"]
                    or attempts[0]["action_id"] != attempts[1]["action_id"]
                    or attempts[0]["request_id"] == attempts[1]["request_id"]
                    or any(item["external_effect"] or item["authorized"] for item in attempts)
                    or attempt_replay != {**attempts[1], "replayed": True}):
                raise RuntimeError("Capability retry or exact replay did not reconcile.")
            args = (repo, packet, work["work_order"], capsule["capsule"], capsule["capsule_sha256"],
                    fingerprint(policy_document(BOUND_POLICY_VERSION)), ledger)
            handoff = review_handoff(*args)
            replay = review_handoff(*args)
            audit = handoff["audit"]
            audit_proof = ledger.verify(audit["audit_chain_sha256"])
            refs = {key: audit["receipt"][key]
                    for key in ("request_id", "subject_sha256", "candidate_sha256", "capsule_sha256")}
            history = review_history(ledger, **refs, trusted_audit_tail=audit["audit_chain_sha256"],
                                     now=audit["audit_recorded_at"])
            try:
                approved_knowledge(None, trusted_owner_digest=None, scope_sha256=refs["candidate_sha256"],
                                   verified_evidence_sha256=history["receipt_sha256"], now=audit["audit_recorded_at"])
            except MemoryBlocked as exc:
                if exc.missing_evidence != ("trusted_owner_digest",):
                    raise RuntimeError("Missing owner knowledge pin was not declared.") from None
            else:
                raise RuntimeError("Unapproved knowledge was accepted.")
        finally:
            ledger.close()
        if (replay["reused_recorded_verification"] is not True or replay["audit"] != handoff["audit"]
                or audit_proof["records"] != 3 or handoff["authorized"] is not False
                or handoff["release_authorized"] is not False):
            raise RuntimeError("Review replay or human authorization boundary did not hold.")
        if handoff["status"] == "ready_for_owner_review":
            checks = handoff["audit"]["receipt"]["checks"]
            if ([entry["passed"] for entry in checks] != [True, True, True, False]
                    or handoff["verification"]["snapshot_sha256"] != behavior["snapshot_sha256"]
                    or checks[-1]["missing_evidence"] != ["owner_approved_precedent"]):
                raise RuntimeError("Bound technical checks or independent human gate did not match.")
        application = {"assessment": ApplicationBlocked(
            "technical_review_not_ready", ("passing_bound_review",)).outcome()}
        rollbacks = []
        if handoff["status"] == "ready_for_owner_review":
            rollback_plan = {"version": ROLLBACK_VERSION, "source_commit": head,
                             "source_tree": git(ROOT, "rev-parse", f"{head}^{{tree}}"),
                             "candidate_snapshot_sha256": handoff["verification"]["snapshot_sha256"],
                             "review_receipt_sha256": handoff["audit"]["receipt_sha256"]}
            rollback_pin = fingerprint(rollback_plan)
            rollbacks = [exercise(rollback_plan, rollback_pin, scenario) for scenario in ROLLBACK_SCENARIOS]
            if ([row["unreconciled_fixture_actions"] for row in rollbacks] != [0, 1]
                    or any(row["baseline_rows_sha256"] != row["restored_rows_sha256"]
                           or row["live_rollback_gate_satisfied"] or row["release_authorized"] for row in rollbacks)):
                raise RuntimeError("Isolated rollback or explicit pending-work accounting did not hold.")
            contract = json.loads(git(ROOT, "show", f"{head}:{APPLICATION_CONTRACT}"))
            application = application_report(head, contract, context=context, staged=staged,
                                             task_rules=task_rules, behavior=behavior, attempts=attempts,
                                             handoff=handoff, history=history)
        return {
            "application_release_assessment": application,
            "isolated_rollback_rehearsal": rollbacks,
            "source_commit": head, "synthetic_staged_path": PATH, "draft_source": "coding_assistant_fixture",
            "planning_packet_sha256": fingerprint(packet), "work_order_sha256": approved,
            "isolated_behavior_check": behavior, "fixed_behavior_cases": 5,
            "simulated_capability_attempts": attempts, "capability_replayed_without_repeating": True,
            "missing_capability_check": missing_capability, "verified_history": history,
            "owner_approved_knowledge_missing": True,
            "base_image": base_image, "base_image_id": base_id,
            "dependency_lock_sha256": sha(ROOT / "scripts/studio-ci/requirements.lock"),
            "image_recipe_sha256": sha(ROOT / "scripts/studio-ci/Dockerfile"),
            "required_modules": list(STUDIO_TESTS), "minimum_tests": MIN_STUDIO_TESTS,
            "builder_receipt": staged["receipt"], "builder_receipt_sha256": staged["receipt_sha256"],
            "builder_context_version": context["version"],
            "builder_replayed_without_restaging": True,
            "verification": handoff["verification"], "review_handoff": handoff["audit"],
            "review_state": handoff["status"], "replayed_without_rerun": True,
            "audit_proof": audit_proof, "release_authorized": False,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--base-image", required=True)
    parser.add_argument("--base-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    evidence = verify(args.image_id, args.base_image, args.base_id)
    args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    if (evidence["review_state"] != "ready_for_owner_review"
            or not (evidence["verification"] or {}).get("test_suite_passed")):
        print("Isolated Studio suite did not pass; output digest is in the receipt.", file=sys.stderr)
        return 1
    print(f"Offline Studio suite passed: {len(STUDIO_TESTS)} required modules, at least {MIN_STUDIO_TESTS} tests.")
    print("Five fixed self-build behavior checks passed in Docker on the disposable draft.")
    print("Scoped simulated retries reconciled; replay repeated neither staging, simulation, nor review.")
    print("Bound review verified technical evidence and replay; human policy approval remained required.")
    print("Agents_365 application review passed seven isolated gates; eight production gates remain blocked.")
    print("Both isolated rollback cases restored the baseline; one candidate-only fixture action requires reconciliation.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
