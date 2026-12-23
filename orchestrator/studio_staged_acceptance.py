"""Independent acceptance evidence view. A suite pass does not fill acceptance criteria."""
from core import fingerprint
from studio_acceptance import STAGED_VERSION, read_acceptance
from studio_packet_verify import is_digest, verify_packet


def staged_acceptance_view(record, packet, review, qa, path=None, digest=None):
    proof = verify_packet(packet)
    if (proof["fixture_verified"] is True or review["release_authorized"] is not False
            or review["steps"]["operations"]["outcome"] != "reconciled"
            or review["builder_receipt_sha256"] != record["receipt_sha256"]
            or qa["builder_receipt_sha256"] != record["receipt_sha256"]
            or qa["candidate_sha256"] != record["receipt"]["candidate_sha256"]
            or qa["release_authorized"] is not False or qa["profile"] != "studio-unit"):
        raise ValueError("Acceptance view requires the reconciled candidate's independent QA.")
    repository = record["work_order"]["repository"]
    binding = {k: qa[k] for k in ("candidate_sha256", "snapshot_sha256", "capsule_sha256",
                                  "output_sha256", "builder_receipt_sha256")}
    if not all(is_digest(value) for value in binding.values()):
        raise ValueError("Candidate or QA evidence is missing.")
    binding["repository"] = repository
    rows = [{"id": f"AC-{i:02}", "requirement": rule}
            for i, rule in enumerate(packet["request"]["criteria"], 1)]
    handoff = {"mode": "draft_project_plan", "acceptance_checklist": rows,
               "evidence": {"review_packet_sha256": proof["packet_sha256"]}}
    status, evidence = "not_configured", None
    if path or digest:
        try:
            if not (path and digest):
                raise ValueError("The external evidence file and its independent pin are both required.")
            evidence = read_acceptance(path, digest, handoff, staged=binding)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
            status = "unverifiable"
        else:
            status = "operator_pinned"
    observed = {row["id"]: row for row in evidence["outcomes"]} if evidence else {}
    criteria = [{**row, "requirement_sha256": fingerprint(row["requirement"]),
                 "outcome": observed.get(row["id"], {}).get("outcome", "missing"),
                 "check": observed.get(row["id"], {}).get("check")} for row in rows]
    return {"status": status, "evidence": evidence, "criteria": criteria, "staged_qa": binding,
            "all_criteria_evidenced_as_passed": bool(criteria) and all(row["outcome"] == "passed" for row in criteria)
                and qa["test_suite_passed"] is True and review["status"] == "ready_for_human_review",
            "template": {"version": STAGED_VERSION, "review_packet_sha256": proof["packet_sha256"],
                         "staged_qa": binding, "repository": repository, "candidate_commit": None,
                         "source": {"run_id": None, "run_attempt": None, "job_id": None, "job_log_sha256": None},
                         "results": [{"id": row["id"], "requirement_sha256": row["requirement_sha256"],
                                      "outcome": None, "check": None} for row in criteria]},
            "acceptance_authorized": False, "release_authorized": False}
