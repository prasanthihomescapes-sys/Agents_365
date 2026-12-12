import tempfile
import unittest
from pathlib import Path

from auth import DomainVerifier, generate_db_key, generate_domain_keypair
from core import Contract, Registry, Orchestrator
from evals.gates import ExecutionGate, PlanViolation, grade
from evals.meeting import GOLDEN_TRANSCRIPT, GOLDEN_ITEMS, FIELDS, evaluate

SCHEMA={"type":"object","required":["value"],"properties":{"value":{"type":"integer"}}}
class GovernanceTests(unittest.TestCase):
    def test_unplanned_operation_denied_before_execution(self):
        called=[]
        gate=ExecutionGate({"steps":["execute"]},lambda e:None,{"execute":lambda:None,"send":lambda:called.append(1)})
        with self.assertRaises(PlanViolation):gate.execute("send")
        self.assertEqual(called,[])
        self.assertFalse(gate.complete())
    def test_frozen_plan_retry_and_grade_history(self):
        with tempfile.TemporaryDirectory() as d:
            reg=Registry()
            calls=[]
            def handler(p):
                calls.append(o.db.execute("SELECT count(*) FROM attempt_plans").fetchone()[0])
                return {"value":0 if len(calls)==1 else p["value"]}
            reg.register(Contract("test","1",("test",),SCHEMA,SCHEMA,"1","exact"),handler,lambda p,out:{"passed":p==out})
            _,pub,_,_=generate_domain_keypair("k1")
            verifier=DomainVerifier("client","personal",{"k1":pub})
            o=Orchestrator(Path(d)/"state.db","client",reg,domain="personal",verifier=verifier,db_key=generate_db_key())
            try:
                t=o.submit("test",{"value":42},"first")
                self.assertEqual(t,o.submit("test",{"value":42},"duplicate"))
                o.run_one()
                self.assertEqual(o.get(t)["status"],"queued")
                o.run_one()
                self.assertEqual(o.get(t)["status"],"review")
                self.assertEqual(calls,[1,2])
                scores=[r[0] for r in o.db.execute("SELECT score FROM attempt_grades ORDER BY attempt")]
                self.assertLess(scores[0],scores[1])
                self.assertEqual(scores[1],100)
                with self.assertRaises(Exception):o.db.execute("UPDATE attempt_plans SET plan='{}'")
            finally:o.db.close()
    def test_golden_detects_wrong_owner_missing_duplicate_and_false_summary(self):
        payload={"transcript":GOLDEN_TRANSCRIPT,"demo":True}
        items=[dict(zip(FIELDS,i)) for i in GOLDEN_ITEMS]
        output={"accepted":items,"issues":[],"minutes":"# Draft meeting minutes","email":"Subject: Draft meeting follow-up"}
        self.assertTrue(evaluate(payload,output)["passed"])
        for bad in [items[:-1],items+[items[0]],[{**items[0],"text":"Untrue decision"}]+items[1:]]:
            self.assertFalse(evaluate(payload,{**output,"accepted":bad})["passed"])
