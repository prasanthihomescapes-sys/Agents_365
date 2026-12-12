import json
import tempfile
import unittest
from signal_bus import Client
from adapters import registry as adapter_registry
from evals.gates import grade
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
    def test_currency_and_date_reject_trailing_newlines_and_non_ascii_digits(self):
        for name in ("personal-finance","business-operations"):
            domain,kind,payload,expected=CASES[name]
            bad_payload={**payload,"currency":"USD\n"}
            with self.subTest(case=name,check="ingress"):
                self.assertEqual(self.c.domains[domain].registry.eligible(kind,bad_payload),[])
                with self.assertRaisesRegex(ValueError,"Signal not allowed in this domain or edition"):
                    self.c.publish(domain,"fixture",f"bad-cur-{name}",kind,bad_payload)
            with self.subTest(case=name,check="output"):
                contract,_,rubric=self.c.domains[domain].registry.entries[f"{name}@1"]
                plan={"steps":["execute"]}
                actual=[{"step":"execute","phase":"started"},{"step":"execute","phase":"completed"}]
                bad_output={**expected,"currency":"USD\n"}
                res=grade(contract,plan,actual,payload,bad_output,rubric)
                self.assertFalse(res["checks"]["output_schema"])
                self.assertFalse(res["passed"])
        life_domain,life_kind,life_payload,_=CASES["life-management"]
        for label,bad_date in (("newline","2026-11-28\n"),("unicode_digits","\u0662\u0660\u0662\u0666-\u0661\u0661-\u0662\u0668")):
            bad_as_of={**life_payload,"as_of":bad_date}
            bad_due={**life_payload,"tasks":[{**life_payload["tasks"][0],"due":bad_date}]}
            for field,bad_payload in (("as_of",bad_as_of),("due",bad_due)):
                with self.subTest(case="life-management",field=field,label=label):
                    self.assertEqual(self.c.domains[life_domain].registry.eligible(life_kind,bad_payload),[])
                    with self.assertRaisesRegex(ValueError,"Signal not allowed in this domain or edition"):
                        self.c.publish(life_domain,"fixture",f"bad-life-{field}-{label}",life_kind,bad_payload)
        exec_domain,exec_kind,exec_payload,_=CASES["executive-operations"]
        for label,bad_date in (("newline","2026-11-28\n"),("unicode_digits","\u0662\u0660\u0662\u0666-\u0661\u0661-\u0662\u0668")):
            bad_payload={**exec_payload,"as_of":bad_date}
            with self.subTest(case="executive-operations",label=label):
                self.assertEqual(self.c.domains[exec_domain].registry.eligible(exec_kind,bad_payload),[])
                with self.assertRaisesRegex(ValueError,"Signal not allowed in this domain or edition"):
                    self.c.publish(exec_domain,"fixture",f"bad-exec-{label}",exec_kind,bad_payload)
        areg=adapter_registry()
        risk_row={"id":"r1","task":"Report","owner":"A","deadline":"2026-01-01","evidence":"Report"}
        self.assertEqual(areg.eligible("commitments.risk",{"records":[risk_row],"as_of":"2026-11-28"}),["risk-deadline@1"])
        for bad_date in ("2026-11-28\n","\u0662\u0660\u0662\u0666-\u0661\u0661-\u0662\u0668"):
            with self.subTest(case="commitments.risk",bad_date=bad_date):
                self.assertEqual(areg.eligible("commitments.risk",{"records":[risk_row],"as_of":bad_date}),[])
