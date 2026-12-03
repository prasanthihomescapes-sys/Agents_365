"""Assemble a draft build handoff from an exact verified local Studio review."""
from studio_packet_verify import verify_packet

VERSION = "studio-build-brief-v1"


def build_brief(packet, snapshot):
    """The snapshot must come from the caller's trusted current Studio ledger."""
    proof = verify_packet(packet)
    if (not isinstance(snapshot, dict) or snapshot.get("status") != "roles_verified"
            or snapshot.get("job_id") != packet["job_id"]
            or snapshot.get("release_authorized") is not False):
        raise ValueError("No verified local ledger for this review packet.")
    receipts = packet["roles"]
    if (snapshot.get("verified_roles") != [row["evidence"]["role"] for row in receipts]
            or snapshot.get("role_receipt_sha256") != [row["receipt_sha256"] for row in receipts]
            or snapshot.get("expected_role_count") != proof["roles_verified"]):
        raise ValueError("Packet receipts do not match the verified ledger.")
    request = packet["request"]
    fixture_only = proof["fixture_verified"] is True
    roles = {row["evidence"]["role"]: row["evidence"]["result"] for row in receipts}
    return {
        "version": VERSION,
        "job_id": packet["job_id"],
        "evidence": {
            "review_packet_sha256": proof["packet_sha256"],
            "verified_role_receipts": proof["roles_verified"],
            "fixture_behavior_checks": len(packet["fixture"]["checks"]) if fixture_only else 0,
            "real_project_checks_run": False,
        },
        "mode": "fictional_fixture_only" if fixture_only else "draft_project_plan",
        "brief": {key: request[key] for key in ("name", "goal", "work_type")},
        "scope": {
            "requested_constraints": request["constraints"],
            "architecture_draft": roles["architecture"]["summary"],
            "builder_draft": roles["build"]["summary"],
            "approved_repository": None,
            "approved_base_commit": None,
            "approved_paths": [],
        },
        "acceptance_checklist": [
            {"id": f"AC-{index:02}", "requirement": requirement, "real_project_status": "not_run"}
            for index, requirement in enumerate(request["criteria"], 1)
        ],
        "independent_review_plan": roles["qa"]["summary"],
        "next_human_decision": (
            "Review the fictional example; it is not permission to execute on a real repository."
            if fixture_only else
            "Confirm the repository, base commit, allowed paths and independent reviewer before requesting a build."
        ),
        "execution_authorized": False,
        "release_authorized": False,
    }
