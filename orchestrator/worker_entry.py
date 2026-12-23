"""Fixed worker dispatch, JSON stdin/stdout only. Never receives the client database."""
import json
import sys
from pathlib import Path
from workers import ledger, risk, followup, briefing

def meeting(p):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"meeting-to-action"))
    from agent import build_graph
    from local_model import require_local_model
    payload=dict(p)
    if not payload.get("demo"):
        payload["model"]=require_local_model(payload.get("model","qwen2.5:3b"))
    out=build_graph().invoke({**payload,"attempts":0,"issues":[]})
    return {k:out[k] for k in ("accepted","issues","minutes","email")}

OPS={"meeting-to-action":meeting,"commitment-ledger":ledger,"risk-deadline":risk,"followup-drafting":followup,"executive-briefing":briefing}
from domain_workers import life, finance, learning, growth, operations, executive
OPS.update({"life-management":life,"personal-finance":finance,"learning-growth":learning,"executive-operations":executive,"business-growth":growth,"business-operations":operations})
if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in OPS: raise SystemExit(2)
    raw=sys.stdin.buffer.read(100001)
    if len(raw)>100000: raise SystemExit(2)
    result=OPS[sys.argv[1]](json.loads(raw))
    sys.stdout.write(json.dumps(result,ensure_ascii=False,allow_nan=False))
