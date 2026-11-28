"""Real abrupt process exit; local disposable data only."""
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from core import Contract,Registry,Orchestrator
from financial_policy import Ledger,BudgetDenied
from signal_bus import Client
from unittest.mock import patch
from evals.golden_domains import CASES

ROOT=Path(__file__).resolve().parents[1]
S={"type":"object","properties":{"value":{"type":"integer"}},"required":["value"],"additionalProperties":False}
def registry():
    r=Registry()
    r.register(Contract("fixture","1",("test",),S,S,"1","exact"),lambda p:dict(p),lambda p,o:{"passed":p==o})
    return r

class CrashRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/"tasks.db"
    def crash(self,script,*args):
        env={**os.environ,"PYTHONPATH":str(ROOT)}
        result=subprocess.run([sys.executable,"-c",script,*map(str,args)],cwd=ROOT,env=env,timeout=30,capture_output=True)
        self.assertEqual(result.returncode,73,result.stderr.decode(errors="replace"))
    def test_abrupt_exit_rolls_back_uncommitted_write(self):
        o=Orchestrator(self.path,"client",registry())
        o.db.close()
        self.crash("import os,sqlite3,sys; d=sqlite3.connect(sys.argv[1]); d.execute('BEGIN IMMEDIATE'); d.execute(\"INSERT INTO events(at,event,details) VALUES(0,'incomplete','{}')\"); os._exit(73)",self.path)
        o=Orchestrator(self.path,"client",registry())
        try:
            self.assertEqual(o.db.execute("SELECT count(*) FROM events WHERE event='incomplete'").fetchone()[0],0)
            self.assertEqual(o.db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        finally:o.db.close()
    def test_committed_financial_reservation_survives_crash(self):
        path=self.root/"budget.db"
        ledger=Ledger.initialize(path,route="scoped-proxy",daily_calls=2,lifetime_calls=2,per_call_microusd=10,daily_microusd=20,lifetime_microusd=20)
        ledger.set_enabled(True)
        self.crash("import os,sys; from financial_policy import Ledger; Ledger(sys.argv[1],sys.argv[2]).reserve('r','g','u','a','scoped-proxy','fixture'); os._exit(73)",path,ledger.identity)
        fresh=Ledger(path,ledger.identity)
        self.assertEqual(fresh.summary()["reserved_microusd"],10)
        self.assertEqual(fresh.summary()["uncertain_calls"],1)
        with self.assertRaises(BudgetDenied):fresh.reserve("r","g","u","a","scoped-proxy","fixture")
    def test_concurrent_identical_submissions_and_changed_payload(self):
        seed=Orchestrator(self.path,"client",registry());seed.db.close()
        barrier=threading.Barrier(8)
        def submit(i):
            o=Orchestrator(self.path,"client",registry())
            try:
                barrier.wait(timeout=15)
                return o.submit("test",{"value":1},"same-key")
            finally:o.db.close()
        with ThreadPoolExecutor(max_workers=8) as pool:
            ids=list(pool.map(submit,range(8)))
        self.assertEqual(len(set(ids)),1)
        o=Orchestrator(self.path,"client",registry())
        try:
            self.assertEqual(o.db.execute("SELECT count(*) FROM tasks").fetchone()[0],1)
            with self.assertRaises(ValueError):o.submit("test",{"value":2},"same-key")
        finally:o.db.close()
    def test_crashed_claim_recovery_is_bounded(self):
        o=Orchestrator(self.path,"client",registry())
        tid=o.submit("test",{"value":1},"job")
        o.db.close()
        self.crash("import os,sys; from core import Registry,Orchestrator; o=Orchestrator(sys.argv[1],'client',Registry()); assert o.claim(); os._exit(73)",self.path)
        o=Orchestrator(self.path,"client",registry())
        try:
            self.assertEqual(o.get(tid)["status"],"running")
            self.assertIsNone(o.claim())
            o.db.execute("UPDATE tasks SET expires=0 WHERE id=?",(tid,))
            self.assertEqual(o.run_one(),tid)
            self.assertEqual(o.get(tid)["attempts"],2)
            self.assertEqual(o.get(tid)["status"],"review")
            self.assertIsNone(o.claim())
        finally:o.db.close()
    def test_signal_ingress_recovery_after_handoff_failure(self):
        root=self.root/"client"
        client=Client(root,"client","enterprise")
        domain,kind,payload,_=CASES["personal-finance"]
        try:
            with patch.object(client,"dispatch",side_effect=RuntimeError("synthetic handoff failure")):
                with self.assertRaises(RuntimeError):client.publish(domain,"fixture","occ",kind,payload)
        finally:client.close()
        fresh=Client(root,"client","enterprise")
        try:
            fresh.recover()
            t=fresh.publish(domain,"fixture","occ",kind,payload)
            self.assertEqual(t,fresh.publish(domain,"fixture","occ",kind,payload))
            self.assertEqual(fresh.domains[domain].db.execute("SELECT count(*) FROM tasks").fetchone()[0],1)
        finally:fresh.close()
    def test_failed_execution_retry_is_bounded(self):
        r=Registry();calls=[]
        def fail(payload):
            calls.append(1)
            raise RuntimeError("synthetic failure")
        r.register(Contract("fixture","1",("test",),S,S,"1","exact"),fail,lambda p,o:{"passed":True})
        o=Orchestrator(self.path,"client",r)
        try:
            t=o.submit("test",{"value":1},"failure")
            o.run_one();o.run_one()
            self.assertIsNone(o.run_one())
            self.assertEqual(o.get(t)["status"],"failed")
            self.assertEqual(len(calls),2)
        finally:o.db.close()
