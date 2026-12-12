"""Clean, fail-closed release validation; run from any directory."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import traceback
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]
PY=sys.executable
_stage_log=threading.local()

def _log(message):
    buf=getattr(_stage_log,"buf",None)
    if buf is not None:
        buf.write(message+"\n")
    else:
        print(message,flush=True)

def run(args,cwd=ROOT,env=None,capture=False):
    _log("+ "+" ".join(map(str,args)))
    buf=getattr(_stage_log,"buf",None)
    if buf is None:
        return subprocess.run(args,cwd=cwd,env=env,check=True,text=True,
                              stdout=subprocess.PIPE if capture else None).stdout
    if capture:
        res=subprocess.run(args,cwd=cwd,env=env,text=True,
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if res.returncode!=0:
            if res.stdout: buf.write(res.stdout)
            if res.stderr: buf.write(res.stderr)
            raise subprocess.CalledProcessError(res.returncode,args,res.stdout,res.stderr)
        return res.stdout
    res=subprocess.run(args,cwd=cwd,env=env,text=True,
                       stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    if res.stdout: buf.write(res.stdout)
    if res.returncode!=0:
        raise subprocess.CalledProcessError(res.returncode,args,res.stdout)
    return None

def require(condition,message):
    if not condition: raise RuntimeError(message)

def preflight():
    paths=run(["git","ls-files","-z"],capture=True).split("\0")
    patterns=[r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",r"\bgh[pousr]_[A-Za-z0-9]{30,}\b",r"\bgithub_pat_[A-Za-z0-9_]{40,}\b",r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b",r"\bAKIA[A-Z0-9]{16}\b"]
    for rel in paths:
        if not rel:continue
        path=ROOT/rel
        if path.is_file() and path.stat().st_size<2_000_000:
            content=path.read_text(encoding="utf-8",errors="ignore")
            require(not any(re.search(pattern,content) for pattern in patterns),"Potential credential in tracked file: "+rel)
        if path.suffix==".py":
            compile(path.read_bytes(),str(path),"exec")
        # These artifact classes must never be versioned.
        require(path.suffix.lower() not in {".db",".sqlite",".sqlite3",".pem",".key",".p12",".pfx"} and path.name!=".env",
                "Forbidden tracked artifact: "+rel)
    run([PY,"-m","pip","check"])

def tests(directory):
    run([PY,"-c",
         "import unittest,sys; suite=unittest.defaultTestLoader.discover('tests'); "
         "r=unittest.TextTestRunner(verbosity=2).run(suite); "
         "sys.exit(0 if r.wasSuccessful() and not r.skipped and r.testsRun>0 else 1)"],
         ROOT/directory)

def smoke():
    # Entirely synthetic, unique temporary client and fresh DB.
    with tempfile.TemporaryDirectory(prefix="agents365-release-") as temp:
        cwd=ROOT/"orchestrator"
        base=[PY,"client_cli.py","--root",temp,"--client","release-ci","--edition","enterprise"]
        fixtures=[("life-management","personal"),("personal-finance","personal"),("learning-growth","personal"),
                  ("executive-operations","business"),("business-growth","business"),("business-operations","business")]
        def cli(*args):return json.loads(run(base+list(args),cwd,capture=True))
        for agent,domain in fixtures:
            submitted=cli("sample",agent,"--occurrence","release-"+agent)
            t=str(submitted["task"])
            require(submitted["domain"]==domain,"wrong domain")
            require(cli("sample",agent,"--occurrence","release-"+agent)==submitted,"duplicate signal")
            require(str(cli("run",domain))==t,"wrong task claimed")
            row=cli("show",domain,t)
            require(row["status"]=="review",f"{agent}: expected review, got {row['status']}")
            require(json.loads(row["evaluation"])["passed"] is True,agent+": evaluation failed")
            cli("review",domain,t,"--owner","ci","--accept")
            require(cli("show",domain,t)["status"]=="succeeded",agent+": acceptance failed")
        cli("adapter-control","personal","personal-finance@1","--no-enabled","--owner","ci","--reason","fixture kill")
        t=str(cli("sample","personal-finance","--occurrence","blocked")["task"])
        cli("run","personal")
        require(cli("show","personal",t)["status"]=="blocked","kill switch failed")
        t=str(cli("sample","life-management","--occurrence","survivor")["task"])
        cli("run","personal")
        require(cli("show","personal",t)["status"]=="review","unrelated adapter failed")

def dashboard():
    from streamlit.testing.v1 import AppTest
    a=AppTest.from_file(str(ROOT/"streamlit_app.py"),default_timeout=90).run()
    require(not a.exception,"Dashboard initial rendering failed")
    a.button[0].click().run()
    require(not a.exception,"Dashboard interaction failed")
    values={m.label:m.value for m in a.metric}
    require(str(values.get("Evaluated drafts"))=="6",f"Dashboard expected six drafts: {values}")
    require(str(values.get("Other outcomes"))=="0","Unexpected dashboard failure")
    _log("Public dashboard smoke passed")

def _run_stage_buffered(fn):
    buf=io.StringIO()
    _stage_log.buf=buf
    error=None
    try:
        fn()
    except BaseException as exc:
        error=exc
        buf.write(traceback.format_exc())
    finally:
        del _stage_log.buf
    return error,buf.getvalue()

def parse_args(argv=None):
    parser=argparse.ArgumentParser(description="Clean, fail-closed release validation.")
    parser.add_argument("--max-workers",type=int,default=5,
                        help="Maximum concurrent validation stages (1 for sequential).")
    args=parser.parse_args(argv)
    if args.max_workers<1:
        parser.error("--max-workers must be >= 1")
    return args

def main(argv=None):
    args=parse_args(argv)
    stages=[("preflight",preflight),("meeting_tests",lambda:tests("meeting-to-action")),
            ("orchestrator_tests",lambda:tests("orchestrator")),("cli_smoke",smoke),("dashboard_smoke",dashboard)]
    evidence={"commit":run(["git","rev-parse","HEAD"],capture=True).strip(),
              "started_utc":datetime.now(timezone.utc).isoformat(),"stages":{}}
    dest=os.environ.get("RELEASE_EVIDENCE")
    failed=False
    try:
        if args.max_workers==1:
            for name,fn in stages:
                try:fn()
                except BaseException:
                    evidence["stages"][name]="failed"
                    failed=True
                    raise
                else:evidence["stages"][name]="passed"
        else:
            with ThreadPoolExecutor(max_workers=min(args.max_workers,len(stages))) as pool:
                futures={name:pool.submit(_run_stage_buffered,fn) for name,fn in stages}
                outcomes={name:futures[name].result() for name,_ in stages}
            for name,_ in stages:
                error,output=outcomes[name]
                status="failed" if error is not None else "passed"
                evidence["stages"][name]=status
                print(f"=== stage: {name} ({status}) ===",flush=True)
                if output:
                    print(output,end="" if output.endswith("\n") else "\n",flush=True)
                if error is not None:
                    failed=True
    finally:
        evidence["finished_utc"]=datetime.now(timezone.utc).isoformat()
        if dest:Path(dest).write_text(json.dumps(evidence,indent=2)+"\n")
        print(json.dumps(evidence,indent=2),flush=True)
    if failed:
        sys.exit(1)
if __name__=="__main__":main()
