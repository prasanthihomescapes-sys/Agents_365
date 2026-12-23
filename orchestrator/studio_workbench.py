"""Local, demo-only meeting workflow for the Agents_365 workbench."""
from domain_workers import executive
from evals.meeting import GOLDEN_TRANSCRIPT, evaluate


def meeting_demo():
    """Produce a verified fictional draft; does not accept arbitrary transcripts."""
    from langsmith import tracing_context

    request = {"transcript": GOLDEN_TRANSCRIPT, "demo": True, "as_of": "2026-01-15"}
    with tracing_context(enabled=False, parent=False):
        meeting = executive(request)["meeting"]
    result = evaluate(request, meeting)
    if result["passed"] is not True:
        raise ValueError("Meeting draft failed its independent evidence checks.")
    items = meeting["accepted"]
    return {
        "minutes": meeting["minutes"],
        "email": meeting["email"],
        "counts": {kind: sum(item["kind"] == kind for item in items)
                   for kind in ("decision", "action", "question")},
        "mode": "fictional_draft",
        "authorization": "none",
    }
