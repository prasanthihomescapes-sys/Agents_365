"""Owner-driven workflow progression. Only owner-accepted upstream outputs are consumed."""
import json
from datetime import date

def advance(o, meeting_id, as_of):
    if date.fromisoformat(as_of).isoformat()!=as_of: raise ValueError("Use ISO date")
    def accepted(t):
        return o.accepted_current(t)
    def submit(kind,payload,stage,parents):
        from core import fingerprint
        lineage=fingerprint([o.evidence_id(o.get(i)) for i in sorted(parents)])
        return o.submit(kind,payload,f"workflow:{meeting_id}:{as_of}:{stage}:{lineage}",parents=parents)
    def result(t): return json.loads(t["output"])
    m=o.get(meeting_id)
    if not m or m["kind"]!="meeting.minutes": raise ValueError("Expected meeting task")
    if not accepted(m): return {"waiting":"meeting acceptance"}
    ledger_id=submit("commitments.normalize",{"items":result(m)["accepted"]},"ledger",[meeting_id])
    ledger=o.get(ledger_id)
    if not accepted(ledger): return {"ledger":ledger_id,"waiting":"ledger acceptance"}
    records=result(ledger)["records"]
    risk_id=submit("commitments.risk",{"records":records,"as_of":as_of},"risk",[ledger_id])
    draft_id=submit("followup.draft",{"records":records},"draft",[ledger_id])
    risk,draft=o.get(risk_id),o.get(draft_id)
    ids={"ledger":ledger_id,"risk":risk_id,"draft":draft_id}
    unavailable=[]
    for name,t in (("risk-deadline",risk),("followup-drafting",draft)):
        if not accepted(t):
            if t["status"] in ("failed","blocked","rejected","succeeded") or not any(o.adapter_generation(a)[0] for a in o.registry.eligible(t["kind"],json.loads(t["payload"]))):
                unavailable.append(name)
            else: return {**ids,"waiting":"branch acceptance"}
    payload={"records":records,"flags":result(risk)["flags"] if accepted(risk) else [],
             "drafts":result(draft)["drafts"] if accepted(draft) else [],"unavailable":unavailable}
    parents=[ledger_id]+[i for i,t in ((risk_id,risk),(draft_id,draft)) if accepted(t)]
    brief=submit("briefing.draft",payload,"brief:"+",".join(unavailable),parents)
    brief_row=o.get(brief)
    if brief_row["status"]=="succeeded" and not accepted(brief_row):
        return {**ids,"waiting":"brief evidence stale; explicit new workflow required","degraded":bool(unavailable)}
    return {**ids,"brief":brief,"degraded":bool(unavailable)}
