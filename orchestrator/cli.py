"""Owner-only local CLI. No network listener or external action endpoints."""
import argparse
import json
import os
import time
from pathlib import Path
from uuid import uuid4
from core import Orchestrator
from adapters import registry,SAMPLE

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--client",required=True)
    p.add_argument("--db",required=True)
    sub=p.add_subparsers(dest="command",required=True)
    s=sub.add_parser("submit"); s.add_argument("--file",type=Path); s.add_argument("--demo",action="store_true"); s.add_argument("--model",default="qwen2.5:3b"); s.add_argument("--idempotency-key")
    sub.add_parser("run")
    sub.add_parser("worker")
    sub.add_parser("metrics")
    sub.add_parser("contracts")
    s=sub.add_parser("show"); s.add_argument("id",type=int)
    s=sub.add_parser("review"); s.add_argument("id",type=int); s.add_argument("--owner",required=True); s.add_argument("--accept",action=argparse.BooleanOptionalAction,required=True)
    s=sub.add_parser("propose"); s.add_argument("id",type=int)
    s=sub.add_parser("promote"); s.add_argument("id",type=int); s.add_argument("--owner",required=True)
    s=sub.add_parser("revoke"); s.add_argument("id",type=int); s.add_argument("--owner",required=True)
    a=p.parse_args()
    os.umask(0o077)
    reg=registry()
    o=Orchestrator(a.db,a.client,reg)
    if a.command=="submit":
        if not a.demo and not a.file: p.error("--file or --demo is required")
        out=o.submit("meeting.minutes",{"transcript":SAMPLE if a.demo else a.file.read_text(encoding="utf-8"),"demo":a.demo,"model":a.model},a.idempotency_key or uuid4().hex)
    elif a.command=="run": out=o.run_one()
    elif a.command=="worker":
        while True:
            if o.run_one() is None: time.sleep(2)
    elif a.command=="metrics": out=o.metrics()
    elif a.command=="contracts": out=[v[0].manifest() for v in reg.entries.values()]
    elif a.command=="show": out=o.get(a.id)
    elif a.command=="review": out=o.review(a.id,a.accept,a.owner)
    elif a.command=="propose": out=o.propose(a.id)
    elif a.command=="promote": out=o.promote(a.id,a.owner)
    else: out=o.revoke(a.id,a.owner)
    print(json.dumps(out,indent=2,ensure_ascii=False))

if __name__=="__main__": main()
