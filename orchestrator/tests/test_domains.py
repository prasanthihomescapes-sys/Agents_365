import json
import tempfile
import unittest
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
    def test_calendar_date_validation(self):
        invalid_dates=("2026-02-31","2026-02-29","2026-13-01","0000-01-01","20260228")
        _,life_kind,life_payload,_=CASES["life-management"]
        _,exec_kind,exec_payload,_=CASES["executive-operations"]
        for bad in invalid_dates:
            with self.subTest(kind=life_kind,field="as_of",date=bad):
                with self.assertRaises(ValueError):
                    self.c.publish("personal","fixture","bad-life-as-of-"+bad,life_kind,{**life_payload,"as_of":bad})
            with self.subTest(kind=life_kind,field="tasks[].due",date=bad):
                bad_tasks=[{**life_payload["tasks"][0],"due":bad}]
                with self.assertRaises(ValueError):
                    self.c.publish("personal","fixture","bad-life-due-"+bad,life_kind,{**life_payload,"tasks":bad_tasks})
            with self.subTest(kind=exec_kind,field="as_of",date=bad):
                with self.assertRaises(ValueError):
                    self.c.publish("business","fixture","bad-exec-as-of-"+bad,exec_kind,{**exec_payload,"as_of":bad})
        leap_life={**life_payload,"as_of":"2024-02-29","tasks":[{**life_payload["tasks"][0],"due":"2024-02-29"}]}
        t=self.c.publish("personal","fixture","leap-life",life_kind,leap_life)
        o=self.c.domains["personal"]
        self.assertEqual(o.run_one(),t)
        self.assertEqual(o.get(t)["status"],"review")
        t_exec=self.c.publish("business","fixture","leap-exec",exec_kind,{**exec_payload,"as_of":"2024-02-29"})
        self.assertIsNotNone(t_exec)
