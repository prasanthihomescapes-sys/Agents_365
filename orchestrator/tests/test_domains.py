import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
import core
import signal_bus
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
    def test_publish_single_encode_skip_dispatch_query_and_recover(self):
        d,k,p,_=CASES["personal-finance"]
        o=self.c.domains[d]
        payload_encodes=0
        dispatch_loads=0
        sql_log=[]
        orig_encode=core.encode
        orig_loads=signal_bus.json.loads
        def count_encode(v):
            nonlocal payload_encodes
            if v==p or (isinstance(v,list) and len(v)>=2 and v[1]==p):
                payload_encodes+=1
            return orig_encode(v)
        def count_loads(s,*a,**kw):
            nonlocal dispatch_loads
            dispatch_loads+=1
            return orig_loads(s,*a,**kw)
        o.db.set_trace_callback(sql_log.append)
        try:
            with mock.patch.object(core,"encode",side_effect=count_encode), \
                 mock.patch.object(signal_bus,"encode",side_effect=count_encode), \
                 mock.patch.object(signal_bus.json,"loads",side_effect=count_loads):
                t1=self.c.publish(d,"fixture","once",k,p)
        finally:
            o.db.set_trace_callback(None)
        self.assertEqual(payload_encodes,1)
        self.assertEqual(dispatch_loads,0)
        self.assertFalse(any("SELECT * FROM signals" in s for s in sql_log))
        # Replay with identical payload should short-circuit before dispatch.
        with mock.patch.object(self.c,"dispatch",side_effect=AssertionError("dispatch should be skipped")):
            self.assertEqual(self.c.publish(d,"fixture","once",k,p),t1)
        # Crash recovery: a signal row with task_id IS NULL must still dispatch from DB.
        sid=core.fingerprint([d,"fixture","crashed",k])
        encoded=core.encode(p)
        with o.tx():
            o.db.execute("INSERT INTO signals VALUES (?,?,?,?,?,?,NULL,?)",
                (sid,"fixture","crashed",core.fingerprint(p),k,encoded,time.time()))
        self.c.recover()
        recovered=o.db.execute("SELECT task_id FROM signals WHERE id=?",(sid,)).fetchone()
        self.assertIsNotNone(recovered["task_id"])
    def test_dashboard_projects_four_columns(self):
        from streamlit.testing.v1 import AppTest
        calls=[]
        orig_get=core.Orchestrator.get
        def spy_get(self_o,task_id,columns=None):
            calls.append(columns)
            return orig_get(self_o,task_id,columns=columns)
        app_path=Path(__file__).resolve().parents[2]/"streamlit_app.py"
        with mock.patch.object(core.Orchestrator,"get",spy_get):
            app=AppTest.from_file(str(app_path),default_timeout=90).run()
            app.button[0].click().run()
        self.assertEqual(len(calls),6)
        self.assertTrue(all(c==("status","output","error","evaluation") for c in calls))
