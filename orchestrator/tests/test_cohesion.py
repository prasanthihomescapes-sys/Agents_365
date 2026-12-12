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
    def test_risk_as_of_calendar_date_validation(self):
        row={"id":"r1","task":"Report","owner":"A","deadline":"next Friday","evidence":"Report"}
        for bad in ("2026-02-31","2026-02-29","2026-13-01","0000-01-01","20260228"):
            with self.subTest(date=bad):
                with self.assertRaises(ValueError):
                    self.o.submit("commitments.risk",{"records":[row],"as_of":bad},"risk-bad-"+bad)
        t=self.o.submit("commitments.risk",{"records":[row],"as_of":"2024-02-29"},"risk-leap")
        self.drain()
        self.assertEqual(self.o.get(t)["status"],"succeeded")
        self.assertEqual(json.loads(self.o.get(t)["output"])["flags"],[{"id":"r1","code":"deadline_requires_resolution"}])
