"""Clean, fail-closed release validation; run from any directory."""
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]
PY=sys.executable
def run(args,cwd=ROOT,env=None,capture=False):
    print("+", " ".join(map(str,args)),flush=True)
    return subprocess.run(args,cwd=cwd,env=env,check=True,text=True,
                          stdout=subprocess.PIPE if capture else None).stdout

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
        require(path.suffix.lower() not in {".db",".sqlite",".sqlite3",".pem",".key",".p12",".pfx"} and path.name not in {".env","secrets.toml","agents365-auth.toml","agents365-testers.env","agents365-tester-access.txt"} and not (path.name.startswith(".env.") and path.name!=".env.example"),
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
    require(any(b.key=="guest_login" for b in a.button),"Login gate missing")
    require(not any(b.key in ("run_fixture","run_live") for b in a.button),"Demo available before login")
    a.button(key="guest_login").click().run()
    require(not a.exception,"Test login failed")
    require(not any(b.key in ("run_live","request_live") for b in a.button),"Guest has live access")
    a.button(key="run_fixture").click().run()
    require(not a.exception,"Dashboard interaction failed")
    values={m.label:m.value for m in a.metric}
    require(str(values.get("Evaluated drafts"))=="6",f"Dashboard expected six drafts: {values}")
    require(str(values.get("Other outcomes"))=="0","Unexpected dashboard failure")
    a.button(key="run_fixture").click().run()
    require(not a.exception,"Dashboard cache interaction failed")
    require(any("Reused verified fictional" in c.value for c in a.caption),"Cache hit not disclosed")
    from demo_service import DEMO
    from resource_policy import ResourceBusy
    from unittest.mock import patch
    with patch.object(DEMO,"run",side_effect=ResourceBusy("synthetic overload",7)):
        a.button(key="run_fixture").click().run()
    require(not a.exception,"Dashboard overload interaction failed")
    require(any("Try again in 7 seconds" in w.value for w in a.warning),"Overload feedback missing")
    require({m.label:m.value for m in a.metric}==values,"Overload changed previous results")
    a.checkbox(key="enterprise:life-management").uncheck().run()
    a.button(key="run_fixture").click().run()
    require(not a.exception,"Dashboard adapter control failed")
    changed={m.label:m.value for m in a.metric}
    require(str(changed.get("Blocked adapters"))=="1","Cache ignored disabled adapter")
    require(str(changed.get("Evaluated drafts"))=="5","Disabled adapter affected another result")
    from tester_auth import TesterAuth, code_hash
    import secrets
    code=secrets.token_urlsafe(32)
    raw=json.dumps({"tester01":code_hash("tester01",code)})
    auth=TesterAuth(lambda:raw)
    with patch("tester_auth.TESTERS",auth), patch("demo_service.TESTERS",auth), \
            patch("inference_broker.enabled",return_value=True):
        t=AppTest.from_file(str(ROOT/"streamlit_app.py"),default_timeout=90).run()
        require(not t.exception,"Tester login rendering failed")
        require(not any(b.key=="guest_login" for b in t.button),"Configured tester login allows anonymous entry")
        t.text_input(key="tester_name").set_value("tester01")
        t.text_input(key="tester_code").set_value("wrong")
        next(b for b in t.button if b.label=="Sign in as tester").click().run()
        require(bool(t.error) and not any(b.key=="run_fixture" for b in t.button),"Wrong code admitted")
        t.text_input(key="tester_name").set_value("tester01")
        t.text_input(key="tester_code").set_value(code)
        next(b for b in t.button if b.label=="Sign in as tester").click().run()
        require(not t.exception,"Tester login failed")
        require(any("Tester: tester01" in c.value for c in t.caption),"Tester identity missing")
        require(not any(b.key in ("run_live","request_live") for b in t.button),"Tester has live access")
        require(not any("Super-admin" in e.label for e in t.expander),"Tester has admin access")
        token=t.session_state["tester_token"]
        browser=t.session_state["access_session"]
        t.button(key="run_fixture").click().run()
        require(not t.exception,"Tester fixture interaction failed")
        require(str({m.label:m.value for m in t.metric}.get("Evaluated drafts"))=="6","Tester fixture run failed")
        t.button(key="tester_logout").click().run()
        require(not t.exception,"Tester logout failed")
        require(auth.identity(token,browser) is None,"Logout retained tester session")
        require(not any(b.key=="run_fixture" for b in t.button),"Logout retained dashboard access")
    invalid=TesterAuth(lambda:"malformed")
    with patch("tester_auth.TESTERS",invalid):
        t=AppTest.from_file(str(ROOT/"streamlit_app.py"),default_timeout=90).run()
        require(not t.exception,"Malformed tester configuration crashed UI")
        require(not any(b.key in ("guest_login","run_fixture") for b in t.button),"Malformed config reopened guest entry")
    neon_dashboard()
    print("Public dashboard smoke passed",flush=True)

def neon_dashboard():
    from streamlit.testing.v1 import AppTest
    from unittest.mock import patch
    from dataclasses import replace
    from neon_auth import Config, NeonAuth, URL_ENV
    cfg=Config("https://ep-fixture.neonauth.c-5.ap-southeast-1.aws.neon.tech/agents365/auth",
               "https://agents365.example.test","owner@example.test",enrollment=True)
    payload={"user":{"id":"fixture-owner","email":cfg.email,"emailVerified":False},
             "session":{"id":"fixture-session","userId":"fixture-owner",
                        "expiresAt":datetime.fromtimestamp(datetime.now(timezone.utc).timestamp()+3600,timezone.utc).isoformat()}}
    calls=[]
    def provider(config,path,body=None,cookie=None):
        calls.append(path)
        if path=="/sign-in/email":return {},"fictional.signed-cookie"
        if path.startswith("/get-session"):return payload,None
        if path=="/email-otp/verify-email":payload["user"]["emailVerified"]=True
        return {"status":True},None
    auth=NeonAuth(lambda:cfg,provider)
    def press(app,label):next(b for b in app.button if b.label==label).click().run()
    def signin(app):
        app.text_input(key="neon_email").set_value(cfg.email)
        app.text_input(key="neon_password").set_value("fictional-password-only")
        press(app,"Sign in with email")
    with patch.dict(os.environ,{URL_ENV:cfg.url}), patch("neon_auth.NEON",auth), \
            patch("neon_login.NEON",auth), patch("demo_service.NEON",auth), \
            patch("inference_broker.enabled",return_value=True):
        a=AppTest.from_file(str(ROOT/"streamlit_app.py"),default_timeout=90).run()
        require(not a.exception,"Email login rendering failed")
        require(not any(b.key in ("guest_login","google_login","run_fixture") for b in a.button),"Email gate bypass")
        signin(a)
        require(bool(a.error) and not any(b.key=="run_fixture" for b in a.button),"Unverified email admitted")
        a.text_input(key="enroll_email").set_value(cfg.email)
        a.text_input(key="enroll_password").set_value("fictional-password-only")
        press(a,"Create account and send code")
        require("/sign-up/email" in calls and not a.exception,"Enrollment interaction failed")
        a.text_input(key="verify_email").set_value(cfg.email)
        a.text_input(key="verify_code").set_value("123456")
        press(a,"Verify email")
        require(not a.exception and "/email-otp/verify-email" in calls,"Verification interaction failed")
        signin(a)
        require(not a.exception,"Verified email login failed")
        require(any("setup pending" in c.value for c in a.caption),"Unpinned email promoted to administrator")
        cfg=replace(cfg,admin_id="fixture-owner",enrollment=False)
        a.run()
        require(not any(b.key=="run_fixture" for b in a.button),"Pin change retained old session")
        signin(a)
        require(not a.exception and any(c.value=="Role: Super admin" for c in a.caption),"Pinned admin login failed")
        require(a.session_state["results"]=={} and a.session_state["grades"]=={},"Reauthentication retained prior results")
        require(not any(b.key in ("run_live","request_live","refresh_admin") for b in a.button),"Email admin gained live or browser approval authority")
        token=a.session_state["neon_token"]
        browser=a.session_state["access_session"]
        a.button(key="run_fixture").click().run()
        require(not a.exception,"Email fixture execution failed")
        require(str({m.label:m.value for m in a.metric}.get("Evaluated drafts"))=="6","Email fixture run failed")
        a.button(key="neon_logout").click().run()
        require(not a.exception and auth.identity(token,browser) is None,"Email logout retained authority")
        require(not any(b.key=="run_fixture" for b in a.button),"Email logout retained dashboard access")
        require(a.text_input(key="neon_password").value=="","Password survived logout")

def main():
    stages=[("preflight",preflight),("meeting_tests",lambda:tests("meeting-to-action")),
            ("orchestrator_tests",lambda:tests("orchestrator")),("cli_smoke",smoke),("dashboard_smoke",dashboard)]
    evidence={"commit":run(["git","rev-parse","HEAD"],capture=True).strip(),
              "worktree_dirty":bool(run(["git","status","--porcelain"],capture=True).strip()),
              "started_utc":datetime.now(timezone.utc).isoformat(),"stages":{}}
    dest=os.environ.get("RELEASE_EVIDENCE")
    try:
        for name,fn in stages:
            try:fn()
            except BaseException:
                evidence["stages"][name]="failed"
                raise
            else:evidence["stages"][name]="passed"
    finally:
        evidence["finished_utc"]=datetime.now(timezone.utc).isoformat()
        if dest:Path(dest).write_text(json.dumps(evidence,indent=2)+"\n")
        print(json.dumps(evidence,indent=2))
if __name__=="__main__":main()
