import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from core import Contract,Registry,Orchestrator
from adapters import registry,SAMPLE
from workflow import advance

S={"type":"object","properties":{"value":{"type":"integer"}},"required":["value"],"additionalProperties":False}

class LineageTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"lineage.db"
        self.r=Registry(revision="fixture-build-a")
        self.r.register(Contract("fixture","1",("test",),S,S,"1","exact"),lambda p:dict(p),lambda p,o:{"passed":p==o})
        self.o=Orchestrator(self.path,"test",self.r)
        self.addCleanup(self.o.db.close)
    def execute(self,i,parents=(),accept=True):
        t=self.o.submit("test",{"value":i},str(i),parents=parents)
        self.assertEqual(self.o.run_one(),t)
        self.assertTrue(self.o.output_current(self.o.get(t)))
        if accept:self.o.review(t,True,"owner")
        return t
    def test_changed_build_contract_and_rubric_deny_old_output(self):
        t=self.execute(1,accept=False)
        self.r.revision="fixture-build-b"
        self.assertFalse(self.o.output_current(self.o.get(t)))
        with self.assertRaises(ValueError):self.o.review(t,True,"owner")
        self.r.revision="fixture-build-a"
        c,h,e=self.r.entries["fixture@1"]
        self.r.entries["fixture@1"]=(replace(c,rubric_version="2"),h,e)
        self.assertFalse(self.o.output_current(self.o.get(t)))
    def test_payload_grade_and_output_tamper(self):
        for i,field,value in ((1,"output",'{"value":99}'),(2,"payload",'{"value":99}'),(3,"evaluation",'{"passed":true,"score":100}')):
            t=self.execute(i)
            self.o.db.execute("UPDATE tasks SET "+field+"=? WHERE id=?",(value,t))
            self.assertFalse(self.o.accepted_current(self.o.get(t)))
    def test_parent_reenable_and_recursive_lineage(self):
        a=self.execute(1);b=self.execute(2,[a]);c=self.execute(3,[b])
        self.assertTrue(self.o.accepted_current(self.o.get(c)))
        with self.assertRaises(Exception):self.o.db.execute("DELETE FROM attempt_lineage")
        with self.assertRaises(Exception):self.o.db.execute("DELETE FROM task_dependencies")
        self.o.db.execute("UPDATE tasks SET output=? WHERE id=?",('{"value":500}',a))
        self.assertFalse(self.o.accepted_current(self.o.get(c)))
        with self.assertRaises(ValueError):self.o.submit("test",{"value":4},"child",parents=[c])
    def test_old_missing_lineage_fails_closed(self):
        t=self.execute(1)
        self.o.db.execute("DROP TRIGGER lineage_no_delete")
        self.o.db.execute("DELETE FROM attempt_lineage WHERE task_id=?",(t,))
        self.assertFalse(self.o.accepted_current(self.o.get(t)))
    def test_workflow_stale_meeting_blocks_consumption(self):
        with tempfile.TemporaryDirectory() as root:
            o=Orchestrator(Path(root)/"workflow.db","test",registry())
            try:
                m=o.submit("meeting.minutes",{"transcript":SAMPLE,"demo":True},"meeting")
                o.run_one();o.review(m,True,"owner")
                stage=advance(o,m,"2026-01-02")
                self.assertIn("ledger",stage)
                identity=o.get(m)["agent"]
                o.set_adapter(identity,False,"owner","quarantine")
                o.set_adapter(identity,True,"owner","resume")
                self.assertEqual(advance(o,m,"2026-01-02"),{"waiting":"meeting acceptance"})
                o.run_one()
                self.assertEqual(o.get(stage["ledger"])["status"],"blocked")
            finally:o.db.close()
