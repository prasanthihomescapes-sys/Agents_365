import tempfile
import unittest
from pathlib import Path
from core import Contract, Registry, Orchestrator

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
    def test_query_plans_use_task_indexes(self):
        def plan(sql,args=()):
            return "\n".join(r["detail"] for r in self.o.db.execute("EXPLAIN QUERY PLAN "+sql,args).fetchall())
        self.assertIn("USING INDEX tasks_running_expires",
                      plan("SELECT id,attempts FROM tasks WHERE status='running' AND expires<=?",(1.0,)))
        self.assertIn("USING INDEX tasks_queued_id",
                      plan("SELECT * FROM tasks WHERE status='queued' ORDER BY id LIMIT 1"))
        obs_open=plan("""SELECT t.id,t.agent,t.input_hash,t.status,t.mode,r.accepted FROM tasks t
                         LEFT JOIN reviews r ON r.task_id=t.id
                         WHERE t.route_key=? AND t.id>? ORDER BY t.id""",("rk",0))
        self.assertIn("USING INDEX tasks_route_key_id",obs_open)
        self.assertNotIn("TEMP B-TREE",obs_open)
        obs_bounded=plan("""SELECT t.id,t.agent,t.input_hash,t.status,t.mode,r.accepted FROM tasks t
                            LEFT JOIN reviews r ON r.task_id=t.id
                            WHERE t.route_key=? AND t.id>? AND t.id<=? ORDER BY t.id""",("rk",0,10))
        self.assertIn("USING INDEX tasks_route_key_id",obs_bounded)
        self.assertNotIn("TEMP B-TREE",obs_bounded)
        reopened=Orchestrator(self.path,"client-a",self.reg,lambda k,c:"alpha@1")
        reopened.db.close()

if __name__=="__main__":unittest.main()
