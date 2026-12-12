"""Deterministic domain workflows; no external actions or credentials."""
from datetime import date
from decimal import Decimal
from workers import ledger,risk,followup,briefing

def life(p):
    today=date.fromisoformat(p["as_of"])
    reminders=[]
    for item in p["tasks"]:
        if item["done"]: continue
        delta=(date.fromisoformat(item["due"])-today).days
        if delta<=item["lead_days"]:
            reminders.append({"id":item["id"],"category":item["category"],"days_remaining":delta})
    return {"reminders":sorted(reminders,key=lambda x:(x["days_remaining"],x["id"]))}

def finance(p):
    # Currency amounts are integer minor units, never floating-point money.
    total=sum(x["amount_minor"] for x in p["expenses"])
    return {"currency":p["currency"],"expense_total_minor":total,"remaining_minor":p["budget_minor"]-total}

def learning(p):
    completed=sum(x["done"] for x in p["modules"])
    total=len(p["modules"])
    return {"completed":completed,"total":total,"completion_bps":completed*10000//total if total else 0,
            "next_module":next((x["id"] for x in p["modules"] if not x["done"]),None)}

def growth(p):
    leads=len(p["leads"])
    won=sum(x["stage"]=="won" for x in p["leads"])
    return {"leads":leads,"won":won,"conversion_bps":won*10000//leads if leads else 0,
            "followup_ids":sorted(x["id"] for x in p["leads"] if x["stage"]=="open" and x["followup_due"])}

def operations(p):
    return {"variances":[{"id":x["id"],"schedule_days":x["actual_days"]-x["planned_days"],
                          "cost_minor":x["actual_cost_minor"]-x["planned_cost_minor"]}
                         for x in sorted(p["projects"],key=lambda x:x["id"])],"currency":p["currency"]}

_MEETING_GRAPH=None

def _get_meeting_graph():
    global _MEETING_GRAPH
    if _MEETING_GRAPH is None:
        from pathlib import Path
        import sys
        meeting_dir=str(Path(__file__).resolve().parents[1]/"meeting-to-action")
        if meeting_dir not in sys.path:
            sys.path.insert(0,meeting_dir)
        from agent import build_graph
        _MEETING_GRAPH=build_graph()
    return _MEETING_GRAPH

def executive(p):
    m=_get_meeting_graph().invoke({"transcript":p["transcript"],"demo":p["demo"],"model":p.get("model","qwen2.5:3b"),"attempts":0,"issues":[]})
    records=ledger({"items":m["accepted"]})["records"]
    flags=risk({"records":records,"as_of":p["as_of"]})["flags"]
    drafts=followup({"records":records})["drafts"]
    brief=briefing({"records":records,"flags":flags,"drafts":drafts,"unavailable":[]})
    return {"meeting":{k:m[k] for k in ("accepted","issues","minutes","email")},"records":records,"flags":flags,"drafts":drafts,"brief":brief}
