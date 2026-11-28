"""Independent invariants and golden fixtures for deterministic workers."""
from collections import Counter
from datetime import date
import hashlib
import json

def evaluate(kind,p,o):
    try:
        if kind=="commitment-ledger":
            expected={tuple(i[k] for k in ("text","owner","deadline","evidence")) for i in p["items"] if i["kind"]=="action"}
            actual=[tuple(i[k] for k in ("task","owner","deadline","evidence")) for i in o["records"]]
            ok=len(actual)==len(expected) and set(actual)==expected and all(r["id"]==hashlib.sha256(json.dumps(list(a),sort_keys=True,ensure_ascii=False).encode()).hexdigest() for r,a in zip(o["records"],actual))
        elif kind=="risk-deadline":
            expected=[]
            for r in p["records"]:
                if not r["owner"]: expected.append((r["id"],"missing_owner"))
                d=r["deadline"]
                if not d: expected.append((r["id"],"missing_deadline"))
                else:
                    try:
                        dt=date.fromisoformat(d)
                        if dt.isoformat()!=d: raise ValueError()
                        if dt<date.fromisoformat(p["as_of"]): expected.append((r["id"],"overdue"))
                    except ValueError: expected.append((r["id"],"deadline_requires_resolution"))
            ok=Counter(expected)==Counter((f["id"],f["code"]) for f in o["flags"])
        elif kind=="followup-drafting":
            expected=Counter(tuple(r[k] for k in ("id","owner","task","deadline","evidence")) for r in p["records"])
            ok=expected==Counter(tuple(r[k] for k in ("id","owner","task","deadline","evidence")) for r in o["drafts"]) and all(r["status"]=="draft" and r["recipient"] is None for r in o["drafts"])
        elif kind=="executive-briefing":
            ok=o=={"commitments":len(p["records"]),"risk_flags":len(p["flags"]),"drafts":len(p["drafts"]),"commitment_ids":sorted(r["id"] for r in p["records"]),"unavailable":sorted(p["unavailable"]),"status":"draft"}
        else: ok=False
    except (KeyError,TypeError,ValueError): ok=False
    return {"passed":ok,"invariant":kind}
