import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import workflow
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
    def test_completed_advance_skips_resubmission_and_parses(self):
        m=self.o.submit("meeting.minutes",{"transcript":SAMPLE,"demo":True},"meeting-complete")
        self.drain()
        advance(self.o,m,"2026-01-02");self.drain()
        advance(self.o,m,"2026-01-02");self.drain()
        expected=advance(self.o,m,"2026-01-02");self.drain()
        with mock.patch.object(self.o,"submit",side_effect=AssertionError("submit should not be called")), \
             mock.patch.object(workflow.json,"loads",side_effect=AssertionError("json.loads should not be called")):
            again=advance(self.o,m,"2026-01-02")
        self.assertEqual(again,expected)
        self.assertFalse(again["degraded"])
    def test_advance_loads_payload_on_demand_for_disabled_queued_branch(self):
        m=self.o.submit("meeting.minutes",{"transcript":SAMPLE,"demo":True},"meeting-queued-degraded")
        self.drain()
        advance(self.o,m,"2026-01-02");self.drain()
        waiting=advance(self.o,m,"2026-01-02")
        self.assertEqual(waiting["waiting"],"branch acceptance")
        # Leave risk queued, complete draft, and disable risk-deadline adapter.
        draft_id=waiting["draft"]
        risk_id=waiting["risk"]
        self.o.set_adapter("risk-deadline@1",False,"owner","test")
        # Run only the draft task while risk stays queued (not failed/blocked/rejected).
        self.o.db.execute("UPDATE tasks SET status='succeeded',agent='followup-drafting@1',output=? WHERE id=?",
            (json.dumps({"drafts":[]}),draft_id))
        self.assertEqual(self.o.get(risk_id,columns=("status",))["status"],"queued")
        res=advance(self.o,m,"2026-01-02")
        self.assertTrue(res["degraded"])
        self.assertIn("brief",res)
