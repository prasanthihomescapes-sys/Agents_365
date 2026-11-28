"""Reference transactions and rubric owned by the evaluator, not the agent."""
from collections import Counter
import json

RUBRIC_VERSION="2"
# Independently specified fixture; no import of agent.SAMPLE_ITEMS or agent output.
GOLDEN_TRANSCRIPT="""Maya: We approved the pilot for three stores.
Arun: I will deliver the dashboard by Friday.
Maya: I will share the store list by Wednesday.
Leena: We still need to confirm the pilot budget.
Arun: I will check the data quality."""
GOLDEN_ITEMS=[
    ("decision","Approved pilot for three stores","","","Maya: We approved the pilot for three stores."),
    ("action","Deliver the dashboard","Arun","Friday","Arun: I will deliver the dashboard by Friday."),
    ("action","Share the store list","Maya","Wednesday","Maya: I will share the store list by Wednesday."),
    ("question","Confirm the pilot budget","","","Leena: We still need to confirm the pilot budget."),
    ("action","Check the data quality","Arun","","Arun: I will check the data quality."),
]
FIELDS=("kind","text","owner","deadline","evidence")
def signature(item):
    return tuple(item[k] for k in FIELDS)

def evaluate(payload,output):
    items=output["accepted"]
    source=payload["transcript"]
    signatures=[signature(i) for i in items]
    checks={
        "nonempty":bool(items),
        "exact_evidence":all(i["evidence"] and i["evidence"] in source for i in items),
        "grounded_fields":all(all(not i[f] or i[f].casefold() in i["evidence"].casefold() for f in ("owner","deadline")) for i in items),
        "valid_kinds":all(i["kind"] in ("action","decision","question") and bool(i["text"]) for i in items),
        "no_duplicates":len(set(signatures))==len(signatures),
        "no_unresolved_validation_errors":not output["issues"],
        "golden_exact_match":not payload["demo"] or (source==GOLDEN_TRANSCRIPT and Counter(signatures)==Counter(GOLDEN_ITEMS)),
        "draft_output":output["minutes"].startswith("# Draft meeting minutes") and output["email"].startswith("Subject: Draft meeting follow-up"),
    }
    # Non-fixture semantic entailment and completeness remain unknown.
    return {"passed":all(checks.values()),"checks":checks,"semantic_review_required":not payload["demo"]}

GOLDEN_CASES=[
    {"id":"meeting-001","input":{"transcript":GOLDEN_TRANSCRIPT,"demo":True},"expected_items":GOLDEN_ITEMS},
]
