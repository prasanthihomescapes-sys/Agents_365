"""Clean, fail-closed release validation; run from any directory."""
from pathlib import Path
import importlib.util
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

def load_golden_transcript():
    path=ROOT/"orchestrator"/"evals"/"meeting.py"
    spec=importlib.util.spec_from_file_location("agents365_eval_meeting",path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.GOLDEN_TRANSCRIPT

def latest_checkpoint(path=ROOT/"docs"/"engineering"/"CHECKPOINTS.md"):
    require(path.is_file(),f"Missing checkpoints file: {path}")
    current_id=None
    recorded={}
    for line in path.read_text(encoding="utf-8").splitlines():
        cp_match=re.search(r"\b(CP-\d+)\b",line)
        if cp_match:
            current_id=cp_match.group(1)
        if current_id and current_id not in recorded:
            sha_match=re.search(r"\b([0-9a-f]{40})\b",line)
            if sha_match:
                recorded[current_id]=sha_match.group(1)
    require(bool(recorded),f"No recorded checkpoint SHA found in {path}")
    latest_id=max(recorded,key=lambda cid:int(cid.split("-")[1]))
    return latest_id,recorded[latest_id]

def checkpoint_drift(path=ROOT/"docs"/"engineering"/"CHECKPOINTS.md"):
    cp_id,recorded_sha=latest_checkpoint(path)
    run(["git","cat-file","-e",f"{recorded_sha}^{{commit}}"])
    head_sha=run(["git","rev-parse","HEAD"],capture=True).strip()
    raw=run(["git","log","--reverse","--format=%h%x09%H%x09%s",f"{recorded_sha}..HEAD"],capture=True)
    unrecorded=[]
    for line in raw.splitlines():
        if not line.strip(): continue
        short_sha,full_sha,subject=line.split("\t",2)
        unrecorded.append({"short_sha":short_sha,"sha":full_sha,"subject":subject})
    return {
        "checkpoint_id":cp_id,
        "recorded_commit":recorded_sha,
        "head_commit":head_sha,
        "has_drift":bool(unrecorded),
        "unrecorded_count":len(unrecorded),
        "unrecorded_commits":unrecorded,
    }

def build_repo_snapshots():
    as_of=run(["git","show","-s","--format=%cs","HEAD"],capture=True).strip()
    require(bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}",as_of)),f"Invalid HEAD commit date: {as_of}")
    tracked=[p for p in run(["git","ls-files","-z"],capture=True).split("\0") if p]

    # 1. life-management (personal): ADR lifecycle reminders from docs/engineering/DECISIONS.md
    decisions_text=(ROOT/"docs"/"engineering"/"DECISIONS.md").read_text(encoding="utf-8")
    tasks=[]
    for line in decisions_text.splitlines():
        m=re.match(r"^\|\s*(ADR-\d+)\s*\|\s*(\d{4}-\d{2}-\d{2})\s*\|[^|]*\|[^|]*\|\s*([^|]+?)\s*\|$",line)
        if not m: continue
        adr_id,adr_date,status=m.groups()
        low=status.lower()
        done=not any(tok in low for tok in ("pending","candidate","proposed","partial"))
        tasks.append({"id":adr_id,"category":"renewal" if not done else "other","due":adr_date,"lead_days":7,"done":done})
    require(bool(tasks),"No ADR entries parsed from docs/engineering/DECISIONS.md")

    # 2. personal-finance (personal): tracked docs byte budget
    doc_expenses=[]
    total_repo_bytes=0
    for rel in sorted(tracked):
        p=ROOT/rel
        if not p.is_file(): continue
        size=p.stat().st_size
        total_repo_bytes+=size
        if rel.startswith("docs/"):
            doc_expenses.append({"id":rel[:128],"amount_minor":size})
    require(bool(doc_expenses),"No tracked docs found for personal-finance snapshot")
    budget_minor=max(total_repo_bytes,sum(x["amount_minor"] for x in doc_expenses)+10000)

    # 3. learning-growth (personal): engineering KB entries from docs/engineering/LEARNING_KB.md
    kb_text=(ROOT/"docs"/"engineering"/"LEARNING_KB.md").read_text(encoding="utf-8")
    kb_sections=re.split(r"(?m)^##\s+",kb_text)
    modules=[]
    for section in kb_sections[1:]:
        m=re.match(r"(KB-\d+)\b",section)
        if not m: continue
        low=section.lower()
        done=not any(tok in low for tok in ("pending","remain","verify check-runs","validate the new candidate"))
        modules.append({"id":m.group(1),"done":done})
    require(bool(modules),"No KB entries parsed from docs/engineering/LEARNING_KB.md")

    # 4. executive-operations (business): deterministic fixture transcript with repo HEAD date (no live Ollama)
    exec_payload={"transcript":load_golden_transcript(),"demo":True,"as_of":as_of}

    # 5. business-growth (business): checkpoints + unrecorded drift commits pipeline
    cp_text=(ROOT/"docs"/"engineering"/"CHECKPOINTS.md").read_text(encoding="utf-8")
    leads=[]
    seen_leads=set()
    for line in cp_text.splitlines():
        m=re.search(r"\b(CP-\d+)\b",line)
        if not m: continue
        cid=m.group(1)
        if cid in seen_leads: continue
        seen_leads.add(cid)
        low=line.lower()
        if "failure" in low or "not releasable" in low:
            stage="lost"
        elif any(tok in low for tok in ("passed","verified","green")):
            stage="won"
        else:
            stage="open"
        leads.append({"id":cid,"stage":stage,"followup_due":stage=="open"})
    drift=checkpoint_drift()
    for c in drift["unrecorded_commits"]:
        lid=f"commit-{c['short_sha']}"
        if lid not in seen_leads:
            seen_leads.add(lid)
            leads.append({"id":lid,"stage":"open","followup_due":True})
    require(bool(leads),"No checkpoint leads parsed from docs/engineering/CHECKPOINTS.md")

    # 6. business-operations (business): component file count and byte size variance
    areas=("docs","meeting-to-action","orchestrator","scripts")
    projects=[]
    for area in areas:
        files=[ROOT/rel for rel in tracked if rel.startswith(area+"/") and (ROOT/rel).is_file()]
        file_count=len(files)
        byte_total=sum(f.stat().st_size for f in files)
        projects.append({
            "id":area,
            "planned_days":max(1,file_count-1),
            "actual_days":file_count,
            "planned_cost_minor":max(1000,byte_total-500),
            "actual_cost_minor":byte_total,
        })

    return [
        ("life-management","personal","life.reminders",{"as_of":as_of,"tasks":tasks}),
        ("personal-finance","personal","finance.summary",{"currency":"USD","budget_minor":budget_minor,"expenses":doc_expenses}),
        ("learning-growth","personal","learning.progress",{"modules":modules}),
        ("executive-operations","business","executive.meeting",exec_payload),
        ("business-growth","business","growth.pipeline",{"leads":leads}),
        ("business-operations","business","operations.variance",{"currency":"USD","projects":projects}),
    ]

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
    print("Public dashboard smoke passed",flush=True)

def repo_dogfood():
    snapshots=build_repo_snapshots()
    with tempfile.TemporaryDirectory(prefix="agents365-dogfood-") as temp:
        temp_path=Path(temp)
        client_root=temp_path/"client"
        payload_dir=temp_path/"payloads"
        payload_dir.mkdir()
        cwd=ROOT/"orchestrator"
        base=[PY,"client_cli.py","--root",str(client_root),"--client","release-dogfood","--edition","enterprise"]
        def cli(*args):return json.loads(run(base+list(args),cwd,capture=True))
        verified=[]
        tasks_by_domain={"personal":[],"business":[]}
        payload_files={}
        for agent,domain,kind,payload in snapshots:
            pfile=payload_dir/f"{agent}.json"
            pfile.write_text(json.dumps(payload,indent=2),encoding="utf-8")
            payload_files[agent]=(domain,kind,pfile)
            task_id=str(cli("publish",domain,kind,"--source","repo-snapshot","--occurrence","dogfood-"+agent,"--file",str(pfile)))
            require(str(cli("run",domain))==task_id,f"{agent}: wrong task claimed")
            row=cli("show",domain,task_id)
            require(row["status"]=="review",f"{agent}: expected review, got {row['status']}")
            require(json.loads(row["evaluation"])["passed"] is True,f"{agent}: independent rubric failed")
            verified.append(agent)
            tasks_by_domain[domain].append((agent,task_id))

        # Verify strict domain DB isolation and draft-only review state (never auto-accept).
        require((client_root/"personal"/"state.db").is_file(),"Missing personal domain database")
        require((client_root/"business"/"state.db").is_file(),"Missing business domain database")
        for domain,items in tasks_by_domain.items():
            for agent,task_id in items:
                require(cli("show",domain,task_id)["status"]=="review",f"{agent}: left review state")

        # Verify cross-domain publish fails closed in signal_bus.py.
        _,personal_kind,personal_file=payload_files["personal-finance"]
        cross=subprocess.run(
            base+["publish","business",personal_kind,"--source","repo-snapshot",
                  "--occurrence","cross-domain-check","--file",str(personal_file)],
            cwd=cwd,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE
        )
        require(cross.returncode!=0,"Cross-domain publish unexpectedly succeeded")
        require("Signal not allowed in this domain or edition" in cross.stderr,
                f"Unexpected cross-domain error: {cross.stderr}")

    return {
        "agents_verified":verified,
        "draft_only":True,
        "cross_domain_rejected":True,
        "domains":{d:[a for a,_ in items] for d,items in tasks_by_domain.items()},
    }

def main():
    stages=[("preflight",preflight),("meeting_tests",lambda:tests("meeting-to-action")),
            ("orchestrator_tests",lambda:tests("orchestrator")),("cli_smoke",smoke),("dashboard_smoke",dashboard),
            ("repo_dogfood",repo_dogfood),("checkpoint_drift",checkpoint_drift)]
    evidence={"commit":run(["git","rev-parse","HEAD"],capture=True).strip(),
              "started_utc":datetime.now(timezone.utc).isoformat(),"stages":{}}
    dest=os.environ.get("RELEASE_EVIDENCE")
    try:
        for name,fn in stages:
            try:result=fn()
            except BaseException:
                evidence["stages"][name]="failed"
                raise
            else:
                evidence["stages"][name]="passed"
                if isinstance(result,dict):
                    evidence[name]=result
    finally:
        evidence["finished_utc"]=datetime.now(timezone.utc).isoformat()
        if dest:Path(dest).write_text(json.dumps(evidence,indent=2)+"\n")
        print(json.dumps(evidence,indent=2))
if __name__=="__main__":main()
