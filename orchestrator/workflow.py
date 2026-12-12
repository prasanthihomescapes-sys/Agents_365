"""Owner-driven workflow progression. Only owner-accepted upstream outputs are consumed."""
import json
from datetime import date

def advance(o, meeting_id, as_of):
    if date.fromisoformat(as_of).isoformat()!=as_of: raise ValueError("Use ISO date")
    def accepted(t):
        return t and t["status"]=="succeeded" and o.adapter_generation(t["agent"])[0]
    def stage_idem(stage):
        return f"workflow:{meeting_id}:{as_of}:{stage}"
    def find_stage(stage):
        idem=stage_idem(stage)
        row=o.db.execute("SELECT task_id FROM submissions WHERE idem=?",(idem,)).fetchone()
        if row: return row["task_id"]
        row=o.db.execute("SELECT id FROM tasks WHERE idem=?",(idem,)).fetchone()
        return row["id"] if row else None
    def submit(kind,payload,stage):
        return o.submit(kind,payload,stage_idem(stage))
    def result(t): return json.loads(t["output"])
    m=o.get(meeting_id,columns=("kind","status","agent"))
    if not m or m["kind"]!="meeting.minutes": raise ValueError("Expected meeting task")
    if not accepted(m): return {"waiting":"meeting acceptance"}
    ledger_id=find_stage("ledger")
    if ledger_id is None:
        ledger_id=submit("commitments.normalize",{"items":result(o.get(meeting_id,columns=("output",)))["accepted"]},"ledger")
    ledger=o.get(ledger_id,columns=("status","agent"))
    if not accepted(ledger): return {"ledger":ledger_id,"waiting":"ledger acceptance"}
    records=None
    def get_records():
        nonlocal records
        if records is None:
            records=result(o.get(ledger_id,columns=("output",)))["records"]
        return records
    risk_id=find_stage("risk")
    if risk_id is None:
        risk_id=submit("commitments.risk",{"records":get_records(),"as_of":as_of},"risk")
    draft_id=find_stage("draft")
    if draft_id is None:
        draft_id=submit("followup.draft",{"records":get_records()},"draft")
    risk=o.get(risk_id,columns=("id","kind","status","agent"))
    draft=o.get(draft_id,columns=("id","kind","status","agent"))
    ids={"ledger":ledger_id,"risk":risk_id,"draft":draft_id}
    risk_ok=accepted(risk)
    draft_ok=accepted(draft)
    unavailable=[]
    for name,t,ok in (("risk-deadline",risk,risk_ok),("followup-drafting",draft,draft_ok)):
        if not ok:
            if t["status"] in ("failed","blocked","rejected"):
                unavailable.append(name)
            else:
                t_payload=o.get(t["id"],columns=("payload",))
                if not any(o.adapter_generation(a)[0] for a in o.registry.eligible(t["kind"],json.loads(t_payload["payload"]))):
                    unavailable.append(name)
                else: return {**ids,"waiting":"branch acceptance"}
    brief_stage="brief:"+",".join(unavailable)
    brief=find_stage(brief_stage)
    if brief is None:
        flags=result(o.get(risk_id,columns=("output",)))["flags"] if risk_ok else []
        drafts=result(o.get(draft_id,columns=("output",)))["drafts"] if draft_ok else []
        payload={"records":get_records(),"flags":flags,"drafts":drafts,"unavailable":unavailable}
        brief=submit("briefing.draft",payload,brief_stage)
    return {**ids,"brief":brief,"degraded":bool(unavailable)}
