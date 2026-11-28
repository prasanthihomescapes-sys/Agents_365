import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from access_policy import AccessPolicy,Principal,Denied
from financial_policy import Ledger,BudgetDenied,subject_hash
from security_audit import AuditStore

class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"state.db"
        self.ledger=Ledger.initialize(self.path,route="scoped-proxy",daily_calls=8,lifetime_calls=8,
            per_call_microusd=1,daily_microusd=8,lifetime_microusd=8)
        self.ledger.install_security_audit();self.ledger.set_enabled(True)
        self.policy=AccessPolicy(lambda:AuditStore(self.ledger))
        self.u=Principal("user","u@example.invalid",time.time()+600)
        self.a=Principal("admin","a@example.invalid",time.time()+600)
        env=patch.dict(os.environ,{"AGENTS365_SUPER_ADMIN_EMAIL":self.a.email,"AGENTS365_SUPER_ADMIN_SUB":self.a.subject})
        env.start();self.addCleanup(env.stop)
    def reserve(self,rid,attempt=1):
        return self.ledger.reserve_authorized(rid+":"+str(attempt),rid,self.u.subject,self.a.subject,"scoped-proxy","fixture")
    def test_claim_lifecycle_and_replay(self):
        rid=self.policy.request(self.u,"session")
        with self.assertRaises(BudgetDenied):self.reserve(rid)
        self.policy.decide(self.a,rid,True)
        with self.assertRaises(BudgetDenied):self.reserve(rid)
        with self.policy.activate(self.u,"session",rid):
            self.policy.claim();self.assertTrue(self.policy.valid(rid))
            self.reserve(rid)
            with self.assertRaises(BudgetDenied):self.reserve(rid)
        with self.assertRaises(BudgetDenied):self.reserve(rid,2)
        self.ledger=Ledger(self.path,self.ledger.identity)
        self.assertEqual(self.ledger.summary()["calls_reserved"],1)
        with self.ledger.tx() as (db,c):
            rows=db.execute("SELECT action,actor FROM security_events WHERE grant_id=? ORDER BY sequence",(rid,)).fetchall()
        self.assertEqual([r["action"] for r in rows],["requested","approved","run_started","broker_claimed","used"])
        self.assertEqual(rows[1]["actor"],subject_hash("admin"))
    def test_revocation_blocks_atomic_reservation(self):
        rid=self.policy.request(self.u,"session");self.policy.decide(self.a,rid,True)
        with self.policy.activate(self.u,"session",rid):
            self.policy.claim();self.policy.revoke(self.a,rid)
            self.assertFalse(self.policy.valid(rid))
            with self.assertRaises(BudgetDenied):self.reserve(rid)
    def test_missing_storage_denies_approval(self):
        rid=self.policy.request(self.u,"session")
        self.path.unlink()
        with self.assertRaises(Denied):self.policy.decide(self.a,rid,True)
        with self.assertRaises(Denied):
            with self.policy.activate(self.u,"session",rid):pass
    def test_wrong_subject_and_immutable(self):
        rid=self.policy.request(self.u,"session");self.policy.decide(self.a,rid,True)
        with self.policy.activate(self.u,"session",rid):
            self.policy.claim()
            with self.assertRaises(BudgetDenied):self.ledger.reserve_authorized("wrong",rid,"other","admin","scoped-proxy","fixture")
            with self.assertRaises(BudgetDenied):self.ledger.reserve_authorized("wrong",rid,"user","other","scoped-proxy","fixture")
        with sqlite3.connect(self.path) as db:
            with self.assertRaises(sqlite3.IntegrityError):db.execute("DELETE FROM security_events")
    def test_no_resume_on_restart(self):
        rid=self.policy.request(self.u,"session");self.policy.decide(self.a,rid,True)
        fresh=AccessPolicy(lambda:AuditStore(self.ledger))
        with self.assertRaises(Denied):
            with fresh.activate(self.u,"session",rid):pass
    def test_expiry_durable(self):
        rid=self.policy.request(self.u,"session");self.policy.decide(self.a,rid,True)
        with self.policy.activate(self.u,"session",rid):
            self.policy.claim()
            with patch("financial_policy.now",return_value="2099-01-01T00:00:00+00:00"):
                with self.assertRaises(BudgetDenied):self.reserve(rid)
