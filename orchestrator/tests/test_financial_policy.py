import tempfile
import unittest
import sqlite3
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from financial_policy import Ledger,BudgetDenied

class FinancialTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"budget.db"
        self.ledger=Ledger.initialize(self.path,route="scoped-proxy",daily_calls=4,lifetime_calls=6,
            per_call_microusd=10,daily_microusd=40,lifetime_microusd=60)
    def call(self,i,subject=None,grant=None):
        return self.ledger.reserve("request-"+str(i),grant or "grant-"+str(i),subject or "user-"+str(i),
            "admin","scoped-proxy","fixture")
    def test_default_deny_and_reopen(self):
        with self.assertRaises(BudgetDenied):self.call(0)
        self.ledger.set_enabled(True)
        self.call(0)
        self.ledger=Ledger(self.path,self.ledger.identity)
        with self.assertRaises(BudgetDenied):self.call(0)
        self.assertEqual(self.ledger.summary()["uncertain_calls"],1)
        self.ledger.finish("request-0","uncertain")
        self.assertEqual(self.ledger.summary()["reserved_microusd"],10)
        self.assertEqual(self.ledger.summary()["uncertain_calls"],1)
    def test_concurrent_global_cap(self):
        self.ledger.set_enabled(True)
        def try_call(i):
            try:self.call(i);return 1
            except BudgetDenied:return 0
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(try_call,range(12))),4)
        self.assertEqual(self.ledger.summary()["reserved_microusd"],40)
    def test_subject_and_grant_limits(self):
        self.ledger.set_enabled(True)
        self.call(1,"one","g");self.call(2,"one","g")
        with self.assertRaises(BudgetDenied):self.call(3,"one","new")
        with self.assertRaises(BudgetDenied):self.call(4,"other","g")
        self.call(5,"other","new")
    def test_stop_on_reported_overrun(self):
        self.ledger.set_enabled(True)
        self.call(1)
        with self.assertRaises(BudgetDenied):self.ledger.finish("request-1","returned",1,2,11)
        self.assertFalse(Ledger(self.path,self.ledger.identity).ready("scoped-proxy"))
        with self.assertRaises(BudgetDenied):self.call(2)
        self.assertEqual(self.ledger.summary()["reported_microusd"],11)
    def test_kill_and_wrong_identity(self):
        self.ledger.set_enabled(True)
        self.call(0)
        self.ledger.set_enabled(False)
        with self.assertRaises(BudgetDenied):self.call(1)
        with self.assertRaises(BudgetDenied):Ledger(self.path,"a"*32).summary()
        self.path.unlink()
        with self.assertRaises(BudgetDenied):self.ledger.summary()
        self.assertFalse(self.path.exists())
    def test_immutable_history_and_no_reinitialize(self):
        self.ledger.set_enabled(True);self.call(0)
        self.ledger.finish("request-0","returned",1,2,3)
        with sqlite3.connect(self.path) as db:
            for statement in ("DELETE FROM reservations","UPDATE config SET daily_calls=100","DELETE FROM outcomes","DELETE FROM events"):
                with self.assertRaises(sqlite3.IntegrityError):db.execute(statement)
        with self.assertRaises(FileExistsError):
            Ledger.initialize(self.path,route="scoped-proxy",daily_calls=4,lifetime_calls=6,per_call_microusd=10,daily_microusd=40,lifetime_microusd=60)
    def test_money_limit_stricter_than_call_limit(self):
        path=Path(self.tmp.name)/"limited.db"
        self.ledger=Ledger.initialize(path,route="scoped-proxy",daily_calls=4,lifetime_calls=6,
            per_call_microusd=10,daily_microusd=10,lifetime_microusd=20)
        self.ledger.set_enabled(True);self.call(0)
        with self.assertRaises(BudgetDenied):self.call(1)
    def test_lifetime_across_days(self):
        from unittest.mock import patch
        self.ledger.set_enabled(True)
        for day,n in (("2026-11-28",4),("2026-11-29",2)):
            with patch("financial_policy.now",return_value=day+"T12:00:00+00:00"):
                for i in range(n):self.call(day+str(i))
        with patch("financial_policy.now",return_value="2026-11-30T12:00:00+00:00"):
            with self.assertRaises(BudgetDenied):self.call("last")
    def test_free_route_zero_bound(self):
        path=Path(self.tmp.name)/"free.db"
        ledger=Ledger.initialize(path,route="openrouter-free",daily_calls=2,lifetime_calls=2,
            per_call_microusd=0,daily_microusd=0,lifetime_microusd=0)
        ledger.set_enabled(True)
        ledger.reserve("r","g","s","a","openrouter-free","openrouter/openrouter/free")
        ledger.finish("r","returned",12,20,0)
        self.assertEqual(ledger.summary()["reserved_microusd"],0)
        self.assertEqual(ledger.summary()["reported_cost_count"],1)
