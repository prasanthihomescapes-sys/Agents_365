"""Public presentation contract: only curated fictional outcomes, never raw backend objects."""
from collections import Counter
from evals.meeting import FIELDS,GOLDEN_ITEMS
from evals.golden_domains import CASES

def number(value):
    if type(value) is not int or abs(value)>10**15:
        raise ValueError("Invalid public metric")
    return value

def summary(name,result):
    if name=="life-management":
        return [("Upcoming reminders",number(len(result["reminders"])))]
    if name=="personal-finance":
        return [("Expenses (INR)",f'{number(result["expense_total_minor"])/100:,.2f}'),
                ("Remaining budget (INR)",f'{number(result["remaining_minor"])/100:,.2f}')]
    if name=="learning-growth":
        return [("Completed modules",number(result["completed"])),("Total modules",number(result["total"]))]
    if name=="business-growth":
        return [("Leads",number(result["leads"])),("Wins",number(result["won"])),
                ("Conversion",f'{number(result["conversion_bps"])/100:.2f}%')]
    if name=="business-operations":
        return [("Projects assessed",number(len(result["variances"]))),
                ("Schedule variance (days)",number(sum(number(x["schedule_days"]) for x in result["variances"]))),
                ("Cost variance (INR)",f'{number(sum(number(x["cost_minor"]) for x in result["variances"]))/100:,.2f}')]
    if name=="executive-operations":
        items=result["meeting"]["accepted"]
        if not isinstance(items,list) or len(items)!=len(GOLDEN_ITEMS):
            raise ValueError("Unverified fictional draft")
        if Counter(tuple(item[k] for k in FIELDS) for item in items)!=Counter(GOLDEN_ITEMS):
            raise ValueError("Unverified fictional draft")
        return [("Decisions",1),("Action items",3),("Open questions",1)]
    raise ValueError("Unknown public agent")

def public_outcome(outcome):
    """Create fresh bounded data. Unknown fields and backend diagnostics are discarded."""
    results={}
    for name in CASES:
        row=outcome["results"].get(name)
        if row is None:continue
        state=row.get("state")
        public={"state":"unavailable","metrics":[],"drafts":[]}
        if state=="blocked":
            public["state"]="blocked"
        elif state=="review":
            grade=outcome["grades"].get(name)
            if isinstance(grade,dict) and grade.get("passed") is True:
                try:
                    public["metrics"]=summary(name,row["result"])
                    public["state"]="review"
                    if name=="executive-operations":
                        # Render independently known fictional facts, not provider-controlled
                        # minutes, arbitrary text fields or serialized evaluation objects.
                        public["drafts"]=[f"{text}"+(f" — {owner}" if owner else "")+
                            (f" · Due: {deadline}" if deadline else "") for kind,text,owner,deadline,evidence in GOLDEN_ITEMS]
                except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
                    public={"state":"unavailable","metrics":[],"drafts":[]}
        results[name]=public
    return results
