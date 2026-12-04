"""Format a plain-text decision snapshot from the verified local Studio view."""
from unicodedata import category

OUTCOME_LABELS = {"passed": "Passed", "failed": "Failed", "missing": "No evidence supplied"}
EVIDENCE_LABELS = {
    "not_configured": "No project test evidence configured.",
    "unverifiable": "The configured evidence could not be verified for this review. No results were applied.",
    "verified": "Operator-verified CI record. Studio did not run the tests.",
}


def one_line(value):
    """Keep supplied text from adding fake headings or terminal controls."""
    return "".join(
        char if category(char) not in {"Cc", "Cf", "Zl", "Zp"}
        else char.encode("unicode_escape").decode("ascii")
        for char in value
    )


def decision_summary(handoff, evidence_status, results):
    """Accept only a verified project handoff and its same-render evidence view."""
    if handoff["mode"] != "draft_project_plan" or (evidence_status == "verified") != (results is not None):
        raise ValueError("A decision summary requires a verified project view.")
    if results and results["review_packet_sha256"] != handoff["evidence"]["review_packet_sha256"]:
        raise ValueError("Evidence does not match the review packet.")
    brief = handoff["brief"]
    rows = handoff["acceptance_checklist"]
    observed = results["outcomes"] if results else [
        {"id": row["id"], "outcome": "missing", "check": None} for row in rows
    ]
    if [row["id"] for row in rows] != [row["id"] for row in observed]:
        raise ValueError("Evidence does not match the checklist.")
    labels = [row["outcome"] for row in observed]
    lines = [
        "Agents_365 Studio | Decision summary",
        "",
        f"Title: {one_line(brief['name'])}",
        f"Type: {brief['work_type']}",
        f"Goal: {one_line(brief['goal'])}",
        "Requested constraints: " + (one_line(handoff["scope"]["requested_constraints"]) or "None supplied"),
        "",
        f"Review packet SHA-256: {handoff['evidence']['review_packet_sha256']}",
        f"Verified role receipts: {handoff['evidence']['verified_role_receipts']}",
        f"Project test evidence: {EVIDENCE_LABELS[evidence_status]}",
    ]
    if results:
        lines.extend([
            f"Tested candidate: {results['repository']} @ {results['candidate_commit']}",
            f"GitHub Actions job (attempt {results['run_attempt']}): {results['source_url']}",
            f"Acceptance record SHA-256: {results['record_sha256']}",
            f"Recorded CI log SHA-256: {results['job_log_sha256']}",
        ])
    lines.extend([
        "",
        f"Acceptance checks: {labels.count('passed')} passed, {labels.count('failed')} failed, "
        f"{labels.count('missing')} without evidence.",
    ])
    for planned, actual in zip(rows, observed, strict=True):
        lines.append(f"{planned['id']} | {OUTCOME_LABELS[actual['outcome']]} | {one_line(planned['requirement'])}")
        if actual["check"]:
            lines.append(f"  Observed check: {actual['check']}")
    if "failed" in labels:
        action = "Review failed checks and obtain new evidence for the corrected candidate. Resolve any missing checks."
    elif "missing" in labels:
        action = "Obtain verified evidence for the missing checks before treating the work as validated."
    else:
        action = "Have a human review the exact candidate, scope and evidence. Tests alone do not approve the work."
    lines.extend([
        "",
        f"Next review action: {action}",
        "Execution authorized by this summary: No",
        "Release authorized by this summary: No",
        "This is a point-in-time copy, not an approval or a signed receipt. Reverify the source before deciding.",
    ])
    return "\n".join(lines) + "\n"
