"""Fixed worker dispatch, JSON stdin/stdout only. Never receives the client database."""
import json
import sys
from pathlib import Path
from workers import ledger, risk, followup, briefing

from domain_workers import life, finance, learning, growth, operations, executive, _get_meeting_graph

def meeting(p):
    out=_get_meeting_graph().invoke({**p,"attempts":0,"issues":[]})
    return {k:out[k] for k in ("accepted","issues","minutes","email")}

OPS={"meeting-to-action":meeting,"commitment-ledger":ledger,"risk-deadline":risk,"followup-drafting":followup,"executive-briefing":briefing}
OPS.update({"life-management":life,"personal-finance":finance,"learning-growth":learning,"executive-operations":executive,"business-growth":growth,"business-operations":operations})
if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in OPS: raise SystemExit(2)
    op=OPS[sys.argv[1]]
    stdin=sys.stdin.buffer
    stdout=sys.stdout.buffer
    while True:
        line=stdin.readline(100002)
        if not line: break
        raw=line.rstrip(b"\r\n")
        if len(raw)>100000: raise SystemExit(2)
        result=op(json.loads(raw))
        stdout.write(json.dumps(result,ensure_ascii=False,allow_nan=False).encode("utf-8")+b"\n")
        stdout.flush()
