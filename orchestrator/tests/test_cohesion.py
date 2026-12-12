import json
import tempfile
import unittest
from pathlib import Path
from core import Orchestrator
from adapters import registry, SAMPLE
from workflow import advance
from gateway import ProcessAdapter, AdapterStopped

class CohesionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.o=Orchestrator(Path(self.tmp.name)/"state.db","test",registry())
    def tearDown(self):
        self.o.db.close(); self.tmp.cleanup()
    def drain(self):
        while True:
            t=self.o.run_one()
            if t is None: break
            row=self.o.get(t)
            if row["status"]=="review": self.o.review(t,True,"owner")
    def test_golden_risk_and_draft_survive_kill(self):
        row={"id":"r1","task":"Report","owner":"","deadline":"2026-01-01","evidence":"Report"}
        risk=self.o.submit("commitments.risk",{"records":[row],"as_of":"2026-01-02"},"risk")
        self.drain()
        self.assertEqual(json.loads(self.o.get(risk)["output"])["flags"],[{"id":"r1","code":"missing_owner"},{"id":"r1","code":"overdue"}])
        self.o.set_adapter("risk-deadline@1",False,"owner","test")
        blocked=self.o.submit("commitments.risk",{"records":[row],"as_of":"2026-01-03"},"risk2")
        draft=self.o.submit("followup.draft",{"records":[row]},"draft")
        self.drain()
        self.assertEqual(self.o.get(blocked)["status"],"blocked")
        self.assertEqual(self.o.get(draft)["status"],"succeeded")
        self.assertEqual(json.loads(self.o.get(draft)["output"])["drafts"][0],{**row,"status":"draft","recipient":None})
    def test_end_to_end_degraded(self):
        m=self.o.submit("meeting.minutes",{"transcript":SAMPLE,"demo":True},"meeting")
        self.drain()
        advance(self.o,m,"2026-01-02");self.drain()
        self.o.set_adapter("risk-deadline@1",False,"owner","test")
        advance(self.o,m,"2026-01-02");self.drain()
        result=advance(self.o,m,"2026-01-02")
        self.assertTrue(result["degraded"])
        self.drain()
        brief=json.loads(self.o.get(result["brief"])["output"])
        self.assertEqual((brief["commitments"],brief["drafts"],brief["unavailable"]),(3,3,["risk-deadline"]))
        self.assertEqual(advance(self.o,m,"2026-01-02")["brief"],result["brief"])
    def test_adapter_refuses_disabled_before_launch(self):
        with self.assertRaises(AdapterStopped): ProcessAdapter("risk-deadline",1).invoke({},lambda:False)
    def test_golden_ledger_dedup(self):
        item={"kind":"action","text":"Report","owner":"A","deadline":"","evidence":"A: Report"}
        t=self.o.submit("commitments.normalize",{"items":[item,item]},"ledger")
        self.drain()
        out=json.loads(self.o.get(t)["output"])
        self.assertEqual(len(out["records"]),1)
        self.assertEqual(out["records"][0]["owner"],"A")
    def test_advance_rejects_stale_meeting_generation(self):
        m=self.o.submit("meeting.minutes",{"transcript":SAMPLE,"demo":True},"meeting-stale")
        self.drain()
        self.assertEqual(self.o.get(m)["status"],"succeeded")
        self.o.set_adapter("meeting-to-action@0.3",False,"owner","quarantine")
        self.o.set_adapter("meeting-to-action@0.3",True,"owner","re-enable")
        self.assertEqual(self.o.adapter_generation("meeting-to-action@0.3"),(True,2))
        self.assertEqual(advance(self.o,m,"2026-11-28"),{"waiting":"meeting acceptance"})
        self.assertEqual(self.o.db.execute("SELECT COUNT(*) FROM tasks WHERE kind='commitments.normalize'").fetchone()[0],0)
    def test_advance_rejects_stale_optional_branch_generation(self):
        m=self.o.submit("meeting.minutes",{"transcript":SAMPLE,"demo":True},"meeting-branch-stale")
        self.drain()
        advance(self.o,m,"2026-01-02");self.drain()
        advance(self.o,m,"2026-01-02");self.drain()
        self.o.set_adapter("risk-deadline@1",False,"owner","quarantine")
        self.o.set_adapter("risk-deadline@1",True,"owner","re-enable")
        self.assertEqual(self.o.adapter_generation("risk-deadline@1"),(True,2))
        result=advance(self.o,m,"2026-01-02")
        self.assertEqual(result["waiting"],"branch acceptance")
        self.assertNotIn("brief",result)
        self.assertEqual(self.o.db.execute("SELECT COUNT(*) FROM tasks WHERE kind='briefing.draft'").fetchone()[0],0)
