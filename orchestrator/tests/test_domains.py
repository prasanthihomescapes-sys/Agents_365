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
    def test_executive_meeting_optional_model_validation(self):
        d,k,base,_=CASES["executive-operations"]
        # Omitted model continues to work across editions that include executive-operations.
        t_default=self.c.publish(d,"fixture","exec-omitted",k,base)
        o=self.c.domains[d]
        self.assertEqual(o.run_one(),t_default)
        self.assertEqual(o.get(t_default)["status"],"review")
        # Valid bounded model values are accepted and execute cleanly.
        valid_models=["qwen2.5:3b","llama3.1:8b","a","m"*100,"registry.example.com/org/model-v1_0:latest"]
        for i,model in enumerate(valid_models):
            with self.subTest(valid_model=model):
                t=self.c.publish(d,"fixture",f"exec-valid-{i}",k,{**base,"model":model})
                self.assertEqual(o.run_one(),t)
                self.assertEqual(o.get(t)["status"],"review")
        # Reusing an occurrence ID with a different model raises ValueError.
        with self.assertRaises(ValueError):
            self.c.publish(d,"fixture","exec-valid-0",k,{**base,"model":"llama3.1:8b"})
        # Invalid model values (empty, >100 chars, non-string, unsafe/whitespace/bad prefix) are rejected.
        invalid_models=["","a"*101,None,123,True,["qwen2.5:3b"],"qwen 2.5","qwen;rm -rf /","-qwen",".qwen","/qwen","qwen\t2.5"]
        for i,model in enumerate(invalid_models):
            with self.subTest(invalid_model=model):
                with self.assertRaises(ValueError):
                    self.c.publish(d,"fixture",f"exec-invalid-{i}",k,{**base,"model":model})
        # Closed schema still rejects unknown properties.
        with self.assertRaises(ValueError):
            self.c.publish(d,"fixture","exec-unknown",k,{**base,"model":"qwen2.5:3b","extra":"unexpected"})
        with self.assertRaises(ValueError):
            self.c.publish(d,"fixture","exec-unknown-no-model",k,{**base,"extra":"unexpected"})
        # Works across executive and business editions as well.
        for edition in ("executive","business"):
            with self.subTest(edition=edition),tempfile.TemporaryDirectory() as root:
                c=Client(root,edition,edition)
                try:
                    t=c.publish(d,"fixture","exec-edition",k,{**base,"model":"qwen2.5:3b"})
                    self.assertIsInstance(t,int)
                finally:c.close()
