"""Owner-only local CLI. No network listener or external action endpoints."""
import argparse
import json
import os
import time
from pathlib import Path
from uuid import uuid4
from core import Orchestrator
from adapters import registry,SAMPLE
from workflow import advance

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--client",required=True)
    p.add_argument("--db",required=True)
    sub=p.add_subparsers(dest="command",required=True)
    s=sub.add_parser("submit"); s.add_argument("--file",type=Path); s.add_argument("--demo",action="store_true"); s.add_argument("--model",default="qwen2.5:3b"); s.add_argument("--idempotency-key")
    s=sub.add_parser("run"); s.add_argument("--workers",type=int,default=1)
    s=sub.add_parser("worker"); s.add_argument("--workers",type=int,default=2)
    sub.add_parser("metrics")
    sub.add_parser("contracts")
    sub.add_parser("adapters")
    s=sub.add_parser("adapter-control"); s.add_argument("agent"); s.add_argument("--enabled",action=argparse.BooleanOptionalAction,required=True); s.add_argument("--owner",required=True); s.add_argument("--reason",required=True)
    s=sub.add_parser("advance"); s.add_argument("meeting_id",type=int); s.add_argument("--as-of",required=True)
    sub.add_parser("grades")
    s=sub.add_parser("show"); s.add_argument("id",type=int)
    s=sub.add_parser("review"); s.add_argument("id",type=int); s.add_argument("--owner",required=True); s.add_argument("--accept",action=argparse.BooleanOptionalAction,required=True)
    s=sub.add_parser("propose"); s.add_argument("id",type=int)
    s=sub.add_parser("promote"); s.add_argument("id",type=int); s.add_argument("--owner",required=True)
    s=sub.add_parser("revoke"); s.add_argument("id",type=int); s.add_argument("--owner",required=True)
    a=p.parse_args()
    os.umask(0o077)
    reg=registry()
    o=Orchestrator(a.db,a.client,reg)
    try:
        if a.command=="submit":
            if not a.demo and not a.file: p.error("--file or --demo is required")
            out=o.submit("meeting.minutes",{"transcript":SAMPLE if a.demo else a.file.read_text(encoding="utf-8"),"demo":a.demo,"model":a.model},a.idempotency_key or uuid4().hex)
        elif a.command=="run":
            if a.workers<1: p.error("--workers must be >= 1")
            out=o.run_one() if a.workers==1 else o.run_concurrent(max_workers=a.workers)
        elif a.command=="worker":
            if a.workers<1: p.error("--workers must be >= 1")
            while True:
                if not o.run_concurrent(max_workers=a.workers): time.sleep(2)
        elif a.command=="metrics": out=o.metrics()
        elif a.command=="adapters": out=o.adapter_status()
        elif a.command=="adapter-control": out=o.set_adapter(a.agent,a.enabled,a.owner,a.reason)
        elif a.command=="advance": out=advance(o,a.meeting_id,a.as_of)
        elif a.command=="grades": out=o.attempt_metrics()
        elif a.command=="contracts": out=[v[0].manifest() for v in reg.entries.values()]
        elif a.command=="show": out=o.get(a.id)
        elif a.command=="review": out=o.review(a.id,a.accept,a.owner)
        elif a.command=="propose": out=o.propose(a.id)
        elif a.command=="promote": out=o.promote(a.id,a.owner)
        else: out=o.revoke(a.id,a.owner)
        print(json.dumps(out,indent=2,ensure_ascii=False))
    finally:
        o.db.close()

if __name__=="__main__": main()
