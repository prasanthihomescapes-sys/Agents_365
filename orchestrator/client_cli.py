"""Owner-local six-agent CLI. Source labels are not authentication credentials."""
import argparse
import json
import os
from pathlib import Path
from signal_bus import Client
from evals.golden_domains import CASES

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",required=True)
    p.add_argument("--client",required=True)
    p.add_argument("--edition",choices=["personal","executive","business","enterprise"],required=True)
    sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("status")
    sub.add_parser("recover")
    s=sub.add_parser("sample");s.add_argument("agent",choices=CASES);s.add_argument("--occurrence",required=True)
    s=sub.add_parser("publish");s.add_argument("domain");s.add_argument("kind");s.add_argument("--source",required=True);s.add_argument("--occurrence",required=True);s.add_argument("--file",type=Path,required=True)
    s=sub.add_parser("run");s.add_argument("domain")
    s=sub.add_parser("list");s.add_argument("domain");s.add_argument("--status");s.add_argument("--kind");s.add_argument("--limit",type=int,default=50)
    s=sub.add_parser("drain");s.add_argument("domain");s.add_argument("--max-tasks",type=int,default=100)
    s=sub.add_parser("events");s.add_argument("domain");s.add_argument("--event");s.add_argument("--task-id",type=int);s.add_argument("--limit",type=int,default=50)
    s=sub.add_parser("metrics");s.add_argument("domain")
    s=sub.add_parser("show");s.add_argument("domain");s.add_argument("id",type=int)
    s=sub.add_parser("review");s.add_argument("domain");s.add_argument("id",type=int);s.add_argument("--owner",required=True);s.add_argument("--accept",action=argparse.BooleanOptionalAction,required=True)
    s=sub.add_parser("adapter-control");s.add_argument("domain");s.add_argument("agent");s.add_argument("--enabled",action=argparse.BooleanOptionalAction,required=True);s.add_argument("--owner",required=True);s.add_argument("--reason",required=True)
    a=p.parse_args();os.umask(0o077)
    if a.cmd in ("list","events") and a.limit<1:p.error("--limit must be >= 1")
    if a.cmd=="drain" and a.max_tasks<1:p.error("--max-tasks must be >= 1")
    c=Client(a.root,a.client,a.edition)
    try:
        if a.cmd=="sample":
            d,k,payload,_=CASES[a.agent];out={"domain":d,"task":c.publish(d,"fixture",a.occurrence,k,payload)}
        elif a.cmd=="publish":out=c.publish(a.domain,a.source,a.occurrence,a.kind,json.loads(a.file.read_text()))
        elif a.cmd=="recover":out=c.recover()
        elif a.cmd=="status":out={d:{"adapters":o.adapter_status(),"metrics":o.attempt_metrics(),"queue_counts":o.queue_counts()} for d,o in c.domains.items()}
        else:
            o=c.domains[a.domain]
            if a.cmd=="run":out=o.run_one()
            elif a.cmd=="list":out=o.list_tasks(status=a.status,kind=a.kind,limit=a.limit)
            elif a.cmd=="drain":
                processed=[]
                for _ in range(a.max_tasks):
                    tid=o.run_one()
                    if tid is None:break
                    processed.append(tid)
                out={"domain":a.domain,"processed":processed,"remaining_queued":o.queue_counts().get("queued",0)}
            elif a.cmd=="events":out=o.list_events(event=a.event,task_id=a.task_id,limit=a.limit)
            elif a.cmd=="metrics":out={"tasks":o.metrics(),"attempts":o.attempt_metrics()}
            elif a.cmd=="show":out=o.get(a.id)
            elif a.cmd=="review":out=o.review(a.id,a.accept,a.owner)
            else:out=o.set_adapter(a.agent,a.enabled,a.owner,a.reason)
        print(json.dumps(out,indent=2))
    finally:c.close()
if __name__=="__main__":main()
