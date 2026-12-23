"""Reconcile observed Builder and independent QA evidence before human release review."""
from pathlib import Path

from core import fingerprint
from studio_candidate_skills import candidate_quality
from studio_packet_verify import is_digest
from studio_team_qa import QA_SKILL, ready_for_qa
from studio_verification_runner import snapshot_digest, snapshot_entries
from studio_skill_registry import active_skill
from studio_work_order import check

SKILLS = {"operations": "reliability.reconcile-builder-and-qa@1",
          "release": "release.exact-candidate-review-gate@1"}


def reconcile(record, packet, replay, capsule, digest, result, run_id):
    """Re-read the frozen candidate and bind its exact snapshot to the server QA run."""
    if not isinstance(result, dict):
        return "independent_qa_missing"
    try:
        if ready_for_qa(record, packet, capsule, digest) != run_id:
            return "qa_context_changed"
        receipt, dispatch = record["receipt"], replay["dispatch"]
        plan = dispatch["plan"]
        if not (fingerprint(dispatch) == replay["dispatch_sha256"]
                and fingerprint(plan) == dispatch["plan_sha256"]
                and dispatch["candidate_receipt_sha256"] == record["receipt_sha256"]
                and dispatch["patch_sha256"] == receipt["patch_sha256"]
                and plan["contract_sha256"] == receipt["contract_sha256"]
                and plan["context_sha256"] == receipt["context_sha256"]
                and plan["effect"] == "propose_patch_only"
                and dispatch["release_authorized"] is False and plan["release_authorized"] is False):
            return "builder_dispatch_unverified"

        repo, order, pin = Path(record["candidate_path"]), record["work_order"], record["work_order_sha256"]
        scope = check(repo, packet, order, pin)
        expected = snapshot_digest(snapshot_entries(repo, scope))
        status = result["status"]
        code = result["exit_code"]
        output_bytes = result["output_bytes"]
        if not (result["qa_skill"] == QA_SKILL and result["builder_receipt_sha256"] == record["receipt_sha256"]
                and result["candidate_sha256"] == scope["candidate_sha256"]
                and result["capsule_sha256"] == digest and result["snapshot_sha256"] == expected
                and result["profile"] == capsule["profile"] == "studio-unit"
                and result["image_id"] == capsule["image_id"] and result["runtime"] == "local_docker_only"
                and result["release_authorized"] is False and is_digest(result["output_sha256"])
                and type(output_bytes) is int and output_bytes >= 0 and type(code) is int
                and code not in (125, 126, 127)
                and status == ("verification_passed" if code == 0 else "verification_failed")
                and result["test_suite_passed"] is (code == 0)
                and check(repo, packet, order, pin) == scope):
            return "qa_evidence_unverified"
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return "required_evidence_unavailable"
    return "reconciled"


def review_handoff(record, packet, replay, capsule, digest, result, run_id, *, langgraph):
    """Run both skills on trusted server state. No credentials, release authorization or side effects."""
    steps = {}

    def run(role):
        if role == "operations":
            outcome = reconcile(record, packet, replay, capsule, digest, result, run_id)
        else:
            outcome = "reliability_evidence_required"
            if steps["operations"]["outcome"] == "reconciled":
                if result["status"] != "verification_passed":
                    outcome = "independent_qa_failed"
                else:
                    try:
                        current = candidate_quality(record, packet, langgraph=False)
                        clean = current == replay["quality"] and current["blocks_qa"] is False
                    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                        clean = False
                    outcome = "ready_for_human_review" if clean else "candidate_checks_missing_or_failed"
        steps[role] = {"skill": active_skill(SKILLS[role]), "outcome": outcome}
        return True  # Even a blocked Reliability result must reach Release for explicit disposition.

    if langgraph is True:
        from studio_langgraph import run_roles
        run_roles(tuple(SKILLS), run)
    elif langgraph is False:
        for role in SKILLS:
            run(role)
    else:
        raise ValueError("Missing release handoff routing mode.")
    return {"status": steps["release"]["outcome"], "steps": steps,
            "builder_receipt_sha256": record["receipt_sha256"], "release_authorized": False}
