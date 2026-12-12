"""Owner-local six-agent CLI. Source labels are not authentication credentials."""
import argparse
import json
import os
import sys
from pathlib import Path
from signal_bus import Client
from evals.golden_domains import CASES
from repo_signals import run_dogfood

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
    s=sub.add_parser("dogfood")
    s.add_argument("--repo",type=Path,default=Path(__file__).resolve().parents[1])
    s.add_argument("--source",default="repo-dogfood")
    s.add_argument("--live-ollama",action="store_true",default=False)
    s.add_argument("--out",type=Path,default=None)
    s.add_argument("--strict",action="store_true",default=False)
    s=sub.add_parser("run");s.add_argument("domain")
    s=sub.add_parser("show");s.add_argument("domain");s.add_argument("id",type=int)
    s=sub.add_parser("review");s.add_argument("domain");s.add_argument("id",type=int);s.add_argument("--owner",required=True);s.add_argument("--accept",action=argparse.BooleanOptionalAction,required=True)
    s=sub.add_parser("adapter-control");s.add_argument("domain");s.add_argument("agent");s.add_argument("--enabled",action=argparse.BooleanOptionalAction,required=True);s.add_argument("--owner",required=True);s.add_argument("--reason",required=True)
    a=p.parse_args();os.umask(0o077)
    c=Client(a.root,a.client,a.edition)
    exit_code=0
    try:
        if a.cmd=="sample":
            d,k,payload,_=CASES[a.agent];out={"domain":d,"task":c.publish(d,"fixture",a.occurrence,k,payload)}
        elif a.cmd=="publish":out=c.publish(a.domain,a.source,a.occurrence,a.kind,json.loads(a.file.read_text()))
        elif a.cmd=="dogfood":
            out=run_dogfood(c,a.repo,source=a.source,live_ollama=a.live_ollama)
            if a.out is not None:
                a.out.parent.mkdir(parents=True,exist_ok=True)
                a.out.write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8")
            if a.strict and not (out["summary"]["all_in_review"] and out["summary"]["all_passed"]):
                exit_code=1
        elif a.cmd=="recover":out=c.recover()
        elif a.cmd=="status":out={d:{"adapters":o.adapter_status(),"metrics":o.attempt_metrics()} for d,o in c.domains.items()}
        else:
            o=c.domains[a.domain]
            if a.cmd=="run":out=o.run_one()
            elif a.cmd=="show":out=o.get(a.id)
            elif a.cmd=="review":out=o.review(a.id,a.accept,a.owner)
            else:out=o.set_adapter(a.agent,a.enabled,a.owner,a.reason)
        print(json.dumps(out,indent=2))
    finally:c.close()
    if exit_code: sys.exit(exit_code)
if __name__=="__main__":main()
