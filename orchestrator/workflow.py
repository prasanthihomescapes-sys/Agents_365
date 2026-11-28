"""Owner-driven workflow progression. Only owner-accepted upstream outputs are consumed."""
import json
from datetime import date

def advance(o, meeting_id, as_of):
    if date.fromisoformat(as_of).isoformat()!=as_of: raise ValueError("Use ISO date")
    def accepted(t):
        return t and t["status"]=="succeeded" and o.adapter_generation(t["agent"])[0]
    def submit(kind,payload,stage):
        return o.submit(kind,payload,f"workflow:{meeting_id}:{as_of}:{stage}")
    def result(t): return json.loads(t["output"])
    m=o.get(meeting_id)
    if not m or m["kind"]!="meeting.minutes": raise ValueError("Expected meeting task")
    if not accepted(m): return {"waiting":"meeting acceptance"}
    ledger_id=submit("commitments.normalize",{"items":result(m)["accepted"]},"ledger")
    ledger=o.get(ledger_id)
    if not accepted(ledger): return {"ledger":ledger_id,"waiting":"ledger acceptance"}
    records=result(ledger)["records"]
    risk_id=submit("commitments.risk",{"records":records,"as_of":as_of},"risk")
    draft_id=submit("followup.draft",{"records":records},"draft")
    risk,draft=o.get(risk_id),o.get(draft_id)
    ids={"ledger":ledger_id,"risk":risk_id,"draft":draft_id}
    unavailable=[]
    for name,t in (("risk-deadline",risk),("followup-drafting",draft)):
        if not accepted(t):
            if t["status"] in ("failed","blocked","rejected") or not any(o.adapter_generation(a)[0] for a in o.registry.eligible(t["kind"],json.loads(t["payload"]))):
                unavailable.append(name)
            else: return {**ids,"waiting":"branch acceptance"}
    payload={"records":records,"flags":result(risk)["flags"] if accepted(risk) else [],
             "drafts":result(draft)["drafts"] if accepted(draft) else [],"unavailable":unavailable}
    brief=submit("briefing.draft",payload,"brief:"+",".join(unavailable))
    return {**ids,"brief":brief,"degraded":bool(unavailable)}
