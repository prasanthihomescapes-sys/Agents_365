import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import core
from core import Contract, Registry, Orchestrator, TASK_COLUMNS, encode, fingerprint

SCHEMA={"type":"object","properties":{"value":{"type":"integer"}},"required":["value"],"additionalProperties":False}
def setup_registry():
    reg=Registry()
    for name in ("alpha","beta"):
        reg.register(Contract(name,"1",("test",),SCHEMA,SCHEMA,"1","owner acceptance"),
                     lambda p:dict(p),lambda p,o:{"passed":p==o})
    return reg

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"test.db"
        self.reg=setup_registry()
        self.o=Orchestrator(self.path,"client-a",self.reg,lambda k,c:"alpha@1")
    def tearDown(self):
        self.o.db.close()
        self.temp.cleanup()
    def execute(self,n,accept=True):
        t=self.o.submit("test",{"value":n},str(n))
        self.assertEqual(self.o.run_one(),t)
        self.o.review(t,accept,"owner")
        return t
    def test_idempotency(self):
        t=self.o.submit("test",{"value":1},"key")
        self.assertEqual(t,self.o.submit("test",{"value":1},"key"))
        with self.assertRaises(ValueError):self.o.submit("test",{"value":2},"key")
    def test_isolation(self):
        with self.assertRaises(ValueError):Orchestrator(self.path,"other",self.reg)
    def test_bad_schema(self):
        with self.assertRaises(ValueError):self.o.submit("test",{"value":"bad"},"bad")
    def test_forbidden_effect(self):
        with self.assertRaises(ValueError):
            self.reg.register(Contract("bad","1",("test",),SCHEMA,SCHEMA,"1","x",effects=("send_email",)),None,None)
    def test_crystallization(self):
        for i in range(5):t=self.execute(i)
        rule=self.o.propose(t)
        with self.assertRaises(ValueError):self.o.promote(rule,"owner")
        for i in range(5,8):self.execute(i)
        self.o.promote(rule,"owner")
        t=self.execute(8)
        self.assertEqual(self.o.get(t)["mode"],"rule")
        t=self.execute(9,False)
        self.assertEqual(self.o.get(t)["mode"],"rule")
        t=self.execute(10)
        self.assertEqual(self.o.get(t)["mode"],"inference")
    def test_planner_cannot_escalate(self):
        self.o.planner=lambda k,c:"unauthorized"
        t=self.o.submit("test",{"value":1},"one")
        self.o.run_one();self.o.run_one()
        self.assertEqual(self.o.get(t)["status"],"failed")
    def test_memory(self):
        self.o.remember("agent","key",{"x":1},"owner",1)
        self.assertEqual(self.o.recall("agent","key"),{"x":1})
        self.o.db.execute("UPDATE memory SET expires=0")
        self.assertIsNone(self.o.recall("agent","key"))
    def test_expired_lease(self):
        t=self.o.submit("test",{"value":1},"one")
        lease=self.o.claim()["lease"]
        self.o.db.execute("UPDATE tasks SET expires=0")
        self.assertNotEqual(self.o.claim()["lease"],lease)
    def test_submit_digest_parity_and_single_encode(self):
        reg=Registry()
        schema={"type":"object","properties":{"b":{"type":"string"},"a":{"type":"integer"}},"required":["a","b"],"additionalProperties":False}
        reg.register(Contract("uni","1",("kind.u",),schema,schema,"1","ok"),lambda p:dict(p),lambda p,o:{"passed":p==o})
        o=Orchestrator(Path(self.temp.name)/"parity.db","client-u",reg)
        try:
            payload={"b":"café-✓","a":7}
            encodes=[]
            orig_encode=core.encode
            def counting_encode(v):
                if v is payload or (isinstance(v,list) and len(v)>=2 and v[1] is payload):
                    encodes.append(v)
                return orig_encode(v)
            with mock.patch.object(core,"encode",side_effect=counting_encode):
                t1=o.submit("kind.u",payload,"idem-1")
            self.assertEqual(len(encodes),1)
            self.assertEqual(o.get(t1)["input_hash"],fingerprint(["kind.u",payload]))
            encodes.clear()
            pre_encoded=orig_encode(payload)
            with mock.patch.object(core,"encode",side_effect=counting_encode):
                t2=o.submit("kind.u",payload,"idem-2",occurrence="occ-1",encoded_payload=pre_encoded)
            self.assertEqual(len(encodes),0)
            self.assertEqual(o.get(t2)["input_hash"],fingerprint(["kind.u",payload,"occ-1"]))
        finally:
            o.db.close()
    def test_claim_selects_id_and_run_one_single_parse_and_plan_encode(self):
        t=self.o.submit("test",{"value":99},"single-pass")
        claim_sql=[]
        self.o.db.set_trace_callback(claim_sql.append)
        try:
            claimed=self.o.claim()
        finally:
            self.o.db.set_trace_callback(None)
        self.assertEqual(claimed["id"],t)
        self.assertTrue(any("SELECT id FROM tasks WHERE status='queued'" in s for s in claim_sql))
        self.assertEqual(sum("SELECT *" in s for s in claim_sql),1)
        # Re-queue and verify run_one parses payload once and encodes plan once.
        self.o.db.execute("UPDATE tasks SET status='queued',attempts=0,lease=NULL,expires=NULL WHERE id=?",(t,))
        payload_loads=0
        plan_encodes=0
        orig_loads=core.json.loads
        orig_encode=core.encode
        def count_loads(s,*a,**kw):
            nonlocal payload_loads
            if s==claimed["payload"]:
                payload_loads+=1
            return orig_loads(s,*a,**kw)
        def count_encode(v):
            nonlocal plan_encodes
            if isinstance(v,dict) and "agent_identity" in v and "contract_hash" in v:
                plan_encodes+=1
            return orig_encode(v)
        with mock.patch.object(core.json,"loads",side_effect=count_loads), \
             mock.patch.object(core,"encode",side_effect=count_encode):
            self.assertEqual(self.o.run_one(),t)
        self.assertEqual(payload_loads,1)
        self.assertEqual(plan_encodes,1)
        plan_row=self.o.db.execute("SELECT plan_hash,plan FROM attempt_plans WHERE task_id=?",(t,)).fetchone()
        self.assertEqual(plan_row["plan_hash"],fingerprint(json.loads(plan_row["plan"])))
        ev=self.o.db.execute("SELECT details FROM events WHERE event='plan_frozen' ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(json.loads(ev["details"])["plan_hash"],plan_row["plan_hash"])
    def test_get_column_projection_and_validation(self):
        t=self.o.submit("test",{"value":5},"proj")
        self.o.run_one()
        full=self.o.get(t)
        self.assertEqual(set(full.keys()),TASK_COLUMNS)
        narrow=self.o.get(t,columns=("status","output","error","evaluation"))
        self.assertEqual(set(narrow.keys()),{"status","output","error","evaluation"})
        for k in ("status","output","error","evaluation"):
            self.assertEqual(narrow[k],full[k])
        self.assertIsNone(self.o.get(999999,columns=("status",)))
        for bad in ((),("nonexistent",),"status",("id; DROP TABLE tasks",)):
            with self.assertRaises(ValueError):
                self.o.get(t,columns=bad)

if __name__=="__main__":unittest.main()
