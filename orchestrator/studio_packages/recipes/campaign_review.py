"""Versioned reviewer: check exact evidence and request bounded draft repair."""
SKILL = "campaign.review@1"


def inspect(required, frozen, draft, *, attempt):
    unavailable = [section for section in required if section not in frozen]
    if unavailable:
        return {"status": "blocked_missing_evidence", "missing": unavailable}
    if type(draft) is not list or any(type(row) is not dict for row in draft):
        return {"status": "blocked_invalid_draft", "missing": []}
    observed = [row.get("section") for row in draft]
    if (any(key not in required for key in observed) or len(set(observed)) != len(observed)
            or any(row != frozen[row["section"]] for row in draft)):
        return {"status": "blocked_invalid_draft", "missing": []}
    missing = [key for key in required if key not in observed]
    return {"status": ("ready_for_human_review" if not missing else
                       "request_repair" if attempt == 1 else "blocked_repair_exhausted"), "missing": missing}
