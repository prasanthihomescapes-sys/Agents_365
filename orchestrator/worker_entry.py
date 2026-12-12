"""Fixed worker dispatch, JSON stdin/stdout only. Never receives the client database."""
import json
import sys
from pathlib import Path
from workers import ledger, risk, followup, briefing

def meeting(p):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"meeting-to-action"))
    from agent import build_graph
    out=build_graph().invoke({**p,"attempts":0,"issues":[]})
    return {k:out[k] for k in ("accepted","issues","minutes","email")}

OPS={"meeting-to-action":meeting,"commitment-ledger":ledger,"risk-deadline":risk,"followup-drafting":followup,"executive-briefing":briefing}
from domain_workers import life, finance, learning, growth, operations, executive
OPS.update({"life-management":life,"personal-finance":finance,"learning-growth":learning,"executive-operations":executive,"business-growth":growth,"business-operations":operations})
TYPED_ERROR_EXIT_CODE = 3

if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in OPS: raise SystemExit(2)
    raw=sys.stdin.buffer.read(100001)
    if len(raw)>100000: raise SystemExit(2)
    try:
        result=OPS[sys.argv[1]](json.loads(raw))
    except Exception as exc:
        error_code=getattr(exc,"error_code",None)
        retryable=getattr(exc,"retryable",None)
        if isinstance(error_code,str) and type(retryable) is bool:
            sys.stderr.write(json.dumps({"error_code":error_code,"retryable":retryable},allow_nan=False))
            sys.stderr.flush()
            raise SystemExit(TYPED_ERROR_EXIT_CODE)
        raise
    sys.stdout.write(json.dumps(result,ensure_ascii=False,allow_nan=False))
