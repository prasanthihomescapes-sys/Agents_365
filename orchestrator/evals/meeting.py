"""Reference transactions and rubric owned by the evaluator, not the agent."""
from collections import Counter
import re

RUBRIC_VERSION="3"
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

def lexical_evidence(item,source_lines):
    evidence=item["evidence"]
    if evidence not in source_lines:return False
    match=re.fullmatch(r"([\w .'-]{1,80}):(.*)",evidence)
    label=match.group(1).strip() if match else ""
    body=match.group(2) if match and label else evidence
    token=lambda s: re.findall(r"\w+",s.casefold())
    requested=Counter(token(item["text"]))
    if not requested or requested-Counter(token(body)):return False
    def contiguous(value):
        terms=token(value); evidence_terms=token(body)
        return bool(terms) and any(evidence_terms[i:i+len(terms)]==terms for i in range(len(evidence_terms)))
    owner=item["owner"]
    if owner and (owner.casefold()!=label.casefold() if label else not contiguous(owner)):return False
    return not item["deadline"] or contiguous(item["deadline"])

def expected_drafts(items,issues):
    """Independent serialization contract; never import the agent draft builder."""
    groups={kind:[] for kind in ("decision","action","question")}
    for item in items:
        line=item["text"]
        if item["kind"]=="action":
            line="{} | Owner: {} | Due: {}".format(line,item["owner"] or "Unassigned",item["deadline"] or "Not specified")
        groups[item["kind"]].append("- "+line)
    d,a,q=(len(groups[k]) for k in ("decision","action","question"))
    m=["# Draft meeting minutes","Human review required. Exact quotes are checked; semantic accuracy still requires review.",
       "## Summary","{} decisions, {} action items, {} open questions.".format(d,a,q)]
    e=["Subject: Draft meeting follow-up","","Hi team,","","Please review the following draft meeting outcomes:"]
    for kind,m_title,e_title in (("decision","Decisions","Decisions"),("action","Action items","Actions"),("question","Open questions","Open questions")):
        lines=groups[kind] or ["None extracted."]
        m.extend(["## "+m_title,*lines])
        e.extend(["",e_title+":",*lines])
    m.extend(["## Source evidence",*["- {} — {}".format(i["text"],i["evidence"]) for i in items]])
    if issues:m.extend(["## Validation warnings",*issues])
    e.extend(["","Please confirm the details, responsibilities and deadlines before we proceed.","","Thanks"])
    return "\n".join(m),"\n".join(e)

def evaluate(payload,output):
    items=output["accepted"]
    source=payload["transcript"]
    if not isinstance(items,list) or len(items)>100 or any(not isinstance(i,dict) or set(i)!=set(FIELDS) or any(not isinstance(i[f],str) for f in FIELDS) or i["kind"] not in ("action","decision","question") for i in items):
        return {"passed":False,"checks":{"structure":False},"semantic_review_required":not payload["demo"]}
    signatures=[signature(i) for i in items]
    source_lines={line.strip() for line in source.splitlines() if line.strip()}
    expected_minutes,expected_email=expected_drafts(items,output["issues"])
    checks={
        "nonempty":bool(items),
        "exact_evidence":all(i["evidence"] in source_lines for i in items),
        "grounded_fields":all(lexical_evidence(i,source_lines) for i in items),
        "valid_kinds":all(i["kind"] in ("action","decision","question") and bool(i["text"]) for i in items),
        "no_duplicates":len(set(signatures))==len(signatures),
        "no_unresolved_validation_errors":not output["issues"],
        "golden_exact_match":not payload["demo"] or (source==GOLDEN_TRANSCRIPT and Counter(signatures)==Counter(GOLDEN_ITEMS)),
        "draft_output":output["minutes"]==expected_minutes and output["email"]==expected_email,
    }
    # Non-fixture semantic entailment and completeness remain unknown.
    return {"passed":all(checks.values()),"checks":checks,"semantic_review_required":not payload["demo"]}

GOLDEN_CASES=[
    {"id":"meeting-001","input":{"transcript":GOLDEN_TRANSCRIPT,"demo":True},"expected_items":GOLDEN_ITEMS},
]
