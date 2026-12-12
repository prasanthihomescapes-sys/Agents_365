import json
import tempfile
import time
import unittest
from core import encode, fingerprint
from signal_bus import Client
from evals.golden_domains import CASES
from evals.meeting import GOLDEN_ITEMS, FIELDS

class DomainTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.c=Client(self.tmp.name,"golden","enterprise")
    def tearDown(self):
        self.c.close();self.tmp.cleanup()
    def test_six_golden_transactions(self):
        for name,(domain,kind,payload,expected) in CASES.items():
            with self.subTest(name=name):
                t=self.c.publish(domain,"fixture",name,kind,payload)
                o=self.c.domains[domain]
                self.assertEqual(o.run_one(),t)
                task=o.get(t)
                self.assertEqual(task["status"],"review",task["error"])
                actual=json.loads(task["output"])
                if expected is None:
                    self.assertCountEqual([tuple(i[k] for k in FIELDS) for i in actual["meeting"]["accepted"]],GOLDEN_ITEMS)
                    self.assertEqual(actual["brief"]["commitments"],3)
                    self.assertEqual(actual["brief"]["drafts"],3)
                else:self.assertEqual(actual,expected)
    def test_domain_boundary_and_occurrence(self):
        d,k,p,_=CASES["personal-finance"]
        with self.assertRaises(ValueError):self.c.publish("business","fixture","x",k,p)
        a=self.c.publish(d,"fixture","day1",k,p)
        self.assertEqual(a,self.c.publish(d,"fixture","day1",k,p))
        self.assertNotEqual(a,self.c.publish(d,"fixture","day2",k,p))
        with self.assertRaises(ValueError):self.c.publish(d,"fixture","day1",k,{**p,"budget_minor":1})
    def test_kill_isolation_and_stale_generation(self):
        d,k,p,_=CASES["personal-finance"]
        o=self.c.domains[d]
        a=self.c.publish(d,"fixture","a",k,p);o.run_one()
        o.set_adapter("personal-finance@1",False,"owner","test")
        o.set_adapter("personal-finance@1",True,"owner","test")
        with self.assertRaises(ValueError):o.review(a,True,"owner")
        o.set_adapter("personal-finance@1",False,"owner","test")
        b=self.c.publish(d,"fixture","b",k,p)
        o.run_one();self.assertEqual(o.get(b)["status"],"blocked")
        d,k,p,_=CASES["life-management"]
        t=self.c.publish(d,"fixture","c",k,p);o.run_one()
        self.assertEqual(o.get(t)["status"],"review")
    def test_edition(self):
        with tempfile.TemporaryDirectory() as root:
            c=Client(root,"p","personal")
            try:self.assertEqual(set(c.domains),{"personal"})
            finally:c.close()
    def test_recover_uses_undispatched_index_and_dispatches(self):
        for domain,o in self.c.domains.items():
            plan="\n".join(r["detail"] for r in o.db.execute(
                "EXPLAIN QUERY PLAN SELECT id FROM signals WHERE task_id IS NULL").fetchall())
            self.assertIn("USING INDEX signals_undispatched",plan,domain)
        d,k,p,_=CASES["personal-finance"]
        o=self.c.domains[d]
        sid=fingerprint([d,"fixture","recover-test",k])
        with o.tx():
            o.db.execute("INSERT INTO signals VALUES (?,?,?,?,?,?,NULL,?)",
                         (sid,"fixture","recover-test",fingerprint(p),k,encode(p),time.time()))
        self.c.recover()
        row=o.db.execute("SELECT task_id FROM signals WHERE id=?",(sid,)).fetchone()
        self.assertIsNotNone(row["task_id"])
        self.assertEqual(o.get(row["task_id"])["status"],"queued")
        self.c.recover()
        self.assertEqual(o.db.execute("SELECT task_id FROM signals WHERE id=?",(sid,)).fetchone()["task_id"],row["task_id"])
        self.assertEqual(o.run_one(),row["task_id"])
        self.assertEqual(o.get(row["task_id"])["status"],"review")
