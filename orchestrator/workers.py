"""Pure draft-only worker operations. No orchestrator or database imports."""
from datetime import date
import hashlib
import json

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def ledger(p):
    records={}
    for i in p["items"]:
        if i["kind"]!="action": continue
        # Exact deduplication only; ambiguous semantic matches require review.
        key=digest([i["text"],i["owner"],i["deadline"],i["evidence"]])
        records[key]={"id":key,"task":i["text"],"owner":i["owner"],"deadline":i["deadline"],"evidence":i["evidence"]}
    return {"records":sorted(records.values(),key=lambda x:x["id"])}

def risk(p):
    as_of=date.fromisoformat(p["as_of"])
    flags=[]
    for r in p["records"]:
        codes=[]
        if not r["owner"]: codes.append("missing_owner")
        if not r["deadline"]: codes.append("missing_deadline")
        else:
            try:
                d=date.fromisoformat(r["deadline"])
                if d.isoformat()!=r["deadline"]: raise ValueError()
                if d<as_of: codes.append("overdue")
            except ValueError: codes.append("deadline_requires_resolution")
        flags.extend({"id":r["id"],"code":c} for c in codes)
    return {"flags":sorted(flags,key=lambda x:(x["id"],x["code"]))}

def followup(p):
    return {"drafts":[{"id":r["id"],"owner":r["owner"],"task":r["task"],"deadline":r["deadline"],"evidence":r["evidence"],"status":"draft","recipient":None} for r in sorted(p["records"],key=lambda x:x["id"])]}

def briefing(p):
    return {"commitments":len(p["records"]),"risk_flags":len(p["flags"]),"drafts":len(p["drafts"]),"commitment_ids":sorted(r["id"] for r in p["records"]),"unavailable":sorted(p["unavailable"]),"status":"draft"}
