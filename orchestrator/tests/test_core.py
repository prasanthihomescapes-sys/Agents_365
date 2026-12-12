import tempfile
import unittest
from pathlib import Path

from auth import (
    DomainVerifier,
    OWNER_SCOPES,
    SCOPE_MEMORY,
    SCOPE_PROMOTE,
    SCOPE_REVIEW,
    generate_db_key,
    generate_domain_keypair,
    mint_token,
)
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
        self.priv,self.pub,_,_=generate_domain_keypair("personal-k1")
        self.verifier=DomainVerifier("client-a","personal",{"personal-k1":self.pub})
        self.db_key=generate_db_key()
        owner_tok=mint_token(self.priv,key_id="personal-k1",client="client-a",domain="personal",
                             role="owner",subject="owner",scopes=OWNER_SCOPES)
        self.owner=self.verifier.verify(owner_tok,required_scope=SCOPE_REVIEW)
        self.o=Orchestrator(self.path,"client-a",self.reg,lambda k,c:"alpha@1",
                            domain="personal",verifier=self.verifier,db_key=self.db_key)
    def tearDown(self):
        self.o.db.close()
        self.temp.cleanup()
    def execute(self,n,accept=True):
        t=self.o.submit("test",{"value":n},str(n))
        self.assertEqual(self.o.run_one(),t)
        self.o.review(t,accept,self.owner)
        return t
    def test_idempotency(self):
        t=self.o.submit("test",{"value":1},"key")
        self.assertEqual(t,self.o.submit("test",{"value":1},"key"))
        with self.assertRaises(ValueError):self.o.submit("test",{"value":2},"key")
    def test_isolation(self):
        other_verifier=DomainVerifier("other","personal",{"personal-k1":self.pub})
        with self.assertRaises(ValueError):
            Orchestrator(self.path,"other",self.reg,domain="personal",verifier=other_verifier,db_key=self.db_key)
    def test_bad_schema(self):
        with self.assertRaises(ValueError):self.o.submit("test",{"value":"bad"},"bad")
    def test_forbidden_effect(self):
        with self.assertRaises(ValueError):
            self.reg.register(Contract("bad","1",("test",),SCHEMA,SCHEMA,"1","x",effects=("send_email",)),None,None)
    def test_crystallization(self):
        for i in range(5):t=self.execute(i)
        rule=self.o.propose(t)
        with self.assertRaises(ValueError):self.o.promote(rule,self.owner)
        for i in range(5,8):self.execute(i)
        self.o.promote(rule,self.owner)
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
        self.o.remember("agent","key",{"x":1},self.owner,1)
        self.assertEqual(self.o.recall("agent","key"),{"x":1})
        self.o.db.execute("UPDATE memory SET expires=0")
        self.assertIsNone(self.o.recall("agent","key"))
    def test_expired_lease(self):
        t=self.o.submit("test",{"value":1},"one")
        lease=self.o.claim()["lease"]
        self.o.db.execute("UPDATE tasks SET expires=0")
        self.assertNotEqual(self.o.claim()["lease"],lease)

if __name__=="__main__":unittest.main()
