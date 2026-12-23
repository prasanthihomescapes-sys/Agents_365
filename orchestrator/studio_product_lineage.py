"""Join trusted local Studio checkpoints; do not grant execution or release."""
from core import fingerprint
from engineering_roles import ROLES
from studio_maya_bridge import SKILL as STAGE_SKILL, make_response
from studio_packet_verify import is_digest
from studio_product_adapters import LITERAL
from studio_product_delivery import SKILLS
from studio_team_qa import QA_SKILL


def verify_lineage(*, requirements_pin, intake, order, request, assignment, proposal,
                   response, record, observed, qa=None, review=None, queue_proof=None):
    """Check evidence joins from one run, not signatures or independent attestation."""
    errors = []
    missing = [name for name, value in (("docker_qa", qa), ("human_review_handoff", review),
                                        ("queue_review_receipt", queue_proof)) if value is None]

    def require(test, reason):
        if not test:
            errors.append(reason)

    evidence = {}
    try:
        plan = order["work_order"]
        body = record["receipt"]
        context = request["context"]
        authority = context["authority"]
        candidate = body["candidate_sha256"]
        builder_pin = record["receipt_sha256"]
        retained = {k: v for k, v in intake.items() if k != "receipt_sha256"}
        require(is_digest(requirements_pin) and intake["requirements_sha256"] == requirements_pin
                and intake["receipt_sha256"] == fingerprint(retained)
                and intake["status"] == "ready_for_build_review"
                and intake["execution_authorized"] is False and intake["release_authorized"] is False
                and [r["role"] for r in intake["roles"]] == list(ROLES)
                and all(r["assigned_skill_executed"] is False for r in intake["roles"]),
                "intake_unverified")
        require(intake["review_packet_sha256"] == plan["packet_sha256"] and intake["job_id"] == plan["job_id"]
                and fingerprint(plan) == order["work_order_sha256"] == assignment["work_order_sha256"]
                == proposal["work_order_sha256"] == record["work_order_sha256"]
                and record["work_order"] == plan
                and context["task"]["job_id"] == plan["job_id"]
                and authority["allow_paths"] == plan["allow_paths"]
                and authority["base_commit"] == plan["base_commit"]
                and authority["effect"] == "produce_patch_draft_only"
                and fingerprint(context) == body["context_sha256"],
                "work_order_does_not_match_intake")
        require(assignment["request_sha256"] == proposal["request_sha256"] == fingerprint(request)
                and assignment["contract_sha256"] == request["contract_sha256"] == body["contract_sha256"]
                and proposal["assignment_sha256"] == fingerprint(assignment)
                and proposal["ticket_sha256"] == assignment["ticket_sha256"]
                and proposal["scope_sha256"] == assignment["scope_sha256"]
                and proposal["status"] == "queued_unapproved"
                and proposal["route"] == assignment["route"] == LITERAL
                and proposal["staging_authorized"] is False and proposal["provider_called"] is False
                and all(row["release_authorized"] is False for row in (proposal, order, assignment, request, body)),
                "proposal_does_not_match_task")
        require(response == make_response(request, response["patch"])
                and proposal["response_sha256"] == fingerprint(response)
                and response["patch_sha256"] == proposal["patch_sha256"] == body["patch_sha256"]
                and fingerprint(body) == builder_pin and is_digest(candidate)
                and body["paths"] == plan["allow_paths"] and body["base_commit"] == plan["base_commit"],
                "candidate_does_not_match_proposal")
        if qa is not None:
            require(qa["candidate_sha256"] == candidate and qa["builder_receipt_sha256"] == builder_pin
                    and qa["profile"] == "studio-unit" and qa["runtime"] == "local_docker_only"
                    and qa["qa_skill"] == QA_SKILL and is_digest(qa["snapshot_sha256"])
                    and qa["status"] == "verification_passed" and qa["test_suite_passed"] is True
                    and qa["release_authorized"] is False and type(qa["exit_code"]) is int and qa["exit_code"] == 0
                    and observed.get("qa") == {"skill": QA_SKILL, "output_sha256": fingerprint(qa)},
                    "qa_does_not_match_candidate")
        if review is not None:
            require(review["builder_receipt_sha256"] == builder_pin
                    and review["status"] == "ready_for_human_review" and review["release_authorized"] is False
                    and review["steps"] == {
                        "operations": {"skill": SKILLS["operations"], "outcome": "reconciled"},
                        "release": {"skill": SKILLS["release"], "outcome": "ready_for_human_review"},
                    }
                    and all(observed.get(role) == {"skill": row["skill"], "output_sha256": fingerprint(row)}
                            for role, row in review["steps"].items()), "review_does_not_match_candidate")
        if queue_proof is not None:
            require(qa is not None and queue_proof["ticket_sha256"] == assignment["ticket_sha256"]
                    and queue_proof["status"] == "ready_for_human_review" and queue_proof["release_authorized"] is False
                    and all(is_digest(qa[field]) and queue_proof[field] == qa[field] for field in
                            ("candidate_sha256", "builder_receipt_sha256", "capsule_sha256",
                             "snapshot_sha256", "output_sha256")), "queue_receipt_does_not_match_qa")
        if not missing:
            require(set(observed) == set(ROLES) == set(SKILLS)
                    and all(is_digest(r["output_sha256"]) and
                            (r["skill"] == SKILLS[role] if role != "build" else
                             (r["skill"] == STAGE_SKILL and r["output_sha256"] == builder_pin))
                            for role, r in observed.items()), "versioned_role_evidence_missing")
        if not (missing or errors):
            evidence = {"requirements_sha256": requirements_pin, "intake_receipt_sha256": intake["receipt_sha256"],
                        "request_sha256": proposal["request_sha256"], "response_sha256": proposal["response_sha256"],
                        "candidate_sha256": candidate, "qa_snapshot_sha256": qa["snapshot_sha256"],
                        "queue_proof_sha256": fingerprint(queue_proof), "role_count": len(observed)}
    except (TypeError, KeyError, AttributeError, ValueError, RecursionError):
        errors.append("missing_or_invalid_stage_evidence")
    return {"version": "studio-single-brief-lineage@1",
            "status": "blocked" if missing or errors else "ready_for_human_review",
            "missing": missing, "errors": errors, "verified": evidence,
            "execution_authorized": False, "release_authorized": False}
