"""Real integration suite against disposable CI PostgreSQL; never run on a real database."""
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg.conninfo import conninfo_to_dict
from financial_policy import BudgetDenied
from postgres_budget import PostgresLedger,connect

ADMIN=os.environ.get("AGENTS365_CI_PG_ADMIN","")
RUNTIME=os.environ.get("AGENTS365_CI_PG_RUNTIME","")

class PgTests(unittest.TestCase):
    def setUp(self):
        if os.environ.get("AGENTS365_DISPOSABLE_PG_TEST")!="1":raise RuntimeError("Disposable CI database required")
        for dsn,user in ((ADMIN,"postgres"),(RUNTIME,"agents365_budget_runtime")):
            opts=conninfo_to_dict(dsn)
            if (opts.get("host"),opts.get("port"),opts.get("dbname"),opts.get("user"))!=("127.0.0.1","5432","agents365_ci",user) or any(k in opts for k in ("service","hostaddr","options","servicefile")):
                raise RuntimeError("Refusing nonlocal or unexpected test connection")
        with psycopg.connect(ADMIN,autocommit=True) as db:
            if db.execute("SELECT current_database()").fetchone()[0]!="agents365_ci":
                raise RuntimeError("Wrong database; refusing destructive test setup")
            db.execute("DROP SCHEMA IF EXISTS agents365_budget CASCADE")
            db.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='agents365_budget_runtime') THEN CREATE ROLE agents365_budget_runtime LOGIN PASSWORD 'ci-runtime-only'; END IF; END $$")
        self.admin=PostgresLedger.initialize(ADMIN,route="scoped-proxy",daily_calls=4,lifetime_calls=6,
            per_call_microusd=10,daily_microusd=40,lifetime_microusd=60,require_tls=False)
        with psycopg.connect(ADMIN) as db:
            db.execute((Path(__file__).resolve().parents[1]/"sql"/"runtime_grants.sql").read_text())
        self.runtime=PostgresLedger(RUNTIME,self.admin.identity,require_tls=False)
    def reserve(self,i):
        return self.runtime.reserve("r"+str(i),"g"+str(i),"s"+str(i),"admin","scoped-proxy","fixture")
    def test_cross_connection_cap_and_reopen(self):
        self.admin.set_enabled(True)
        def call(i):
            try:
                PostgresLedger(RUNTIME,self.admin.identity,require_tls=False).reserve("r"+str(i),"g"+str(i),"s"+str(i),"admin","scoped-proxy","fixture")
                return 1
            except BudgetDenied:return 0
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(call,range(12))),4)
        self.assertEqual(self.runtime.summary()["reserved_microusd"],40)
        import json
        self.assertEqual(json.loads(json.dumps(self.runtime.summary()))["reserved_microusd"],40)
        self.assertEqual(self.runtime.summary()["uncertain_calls"],4)
        with self.assertRaises(BudgetDenied):self.reserve(99)
    def test_runtime_cannot_enable_or_delete(self):
        with self.assertRaises(BudgetDenied):self.runtime.set_enabled(True)
        self.admin.set_enabled(True)
        self.reserve(1)
        for sql in ("DELETE FROM agents365_budget.reservations","UPDATE agents365_budget.config SET daily_calls=8","DROP TABLE agents365_budget.outcomes"):
            with self.assertRaises(psycopg.Error):
                with psycopg.connect(RUNTIME) as db:db.execute(sql)
        with self.assertRaises(BudgetDenied):self.reserve(1)
        with self.assertRaises(BudgetDenied):self.runtime.finish("r1","returned",1,2,11)
        self.assertFalse(self.runtime.ready("scoped-proxy"))
        with self.assertRaises(BudgetDenied):self.reserve(2)
        self.assertEqual(self.runtime.summary()["reported_microusd"],11)
    def test_wrong_identity_missing_schema_and_tls(self):
        with self.assertRaises(BudgetDenied):PostgresLedger(RUNTIME,"a"*32,require_tls=False).summary()
        with self.assertRaises(BudgetDenied):connect(RUNTIME)
        with psycopg.connect(ADMIN) as db:db.execute("DROP SCHEMA agents365_budget CASCADE")
        with self.assertRaises(BudgetDenied):self.runtime.summary()
    def test_no_reinitialize_and_unknown_usage(self):
        with self.assertRaises(BudgetDenied):
            PostgresLedger.initialize(ADMIN,route="scoped-proxy",daily_calls=4,lifetime_calls=6,
                per_call_microusd=10,daily_microusd=40,lifetime_microusd=60,require_tls=False)
        self.admin.set_enabled(True);self.reserve(1)
        self.runtime.finish("r1","uncertain")
        self.assertEqual(self.runtime.summary()["reserved_microusd"],10)
        self.assertEqual(self.runtime.summary()["uncertain_calls"],1)
        self.assertEqual(self.runtime.summary()["reported_cost_count"],0)
    def test_admission_isolation_overrides_role_default(self):
        self.admin.set_enabled(True)
        with psycopg.connect(ADMIN) as db:
            db.execute("ALTER ROLE agents365_budget_runtime SET default_transaction_isolation TO 'repeatable read'")
        try:
            with self.runtime.tx() as (db,c):
                self.assertEqual(db.execute("SHOW transaction_isolation").fetchone()[0],"read committed")
                self.assertEqual(db.execute("SHOW synchronous_commit").fetchone()[0],"on")
        finally:
            with psycopg.connect(ADMIN) as db:
                db.execute("ALTER ROLE agents365_budget_runtime RESET default_transaction_isolation")
    def test_durable_security_lifecycle(self):
        import time
        from unittest.mock import patch
        from access_policy import AccessPolicy,Principal
        from security_audit import AuditStore
        self.admin.install_security_audit()
        self.admin.install_database_policy("admin")
        self.admin.set_enabled(True)
        u=Principal("user","u@example.invalid",time.time()+600)
        a=Principal("admin","a@example.invalid",time.time()+600)
        policy=AccessPolicy(lambda:AuditStore(self.runtime))
        with patch.dict(os.environ,{"AGENTS365_SUPER_ADMIN_EMAIL":a.email,"AGENTS365_SUPER_ADMIN_SUB":a.subject}):
            rid=policy.request(u,"session")
            policy.decide(a,rid,True)
            with policy.activate(u,"session",rid):
                policy.claim()
                self.runtime.reserve_authorized(rid+":1",rid,"user","admin","scoped-proxy","openai/fixture")
                policy.revoke(a,rid)
                with self.assertRaises(BudgetDenied):
                    self.runtime.reserve_authorized(rid+":2",rid,"user","admin","scoped-proxy","openai/fixture")
        with psycopg.connect(RUNTIME) as db:
            with self.assertRaises(psycopg.Error):db.execute("DELETE FROM agents365_budget.security_events")
    def test_hardened_direct_sql_denied_and_truncate_guard(self):
        from financial_policy import subject_hash
        self.admin.install_security_audit()
        self.admin.install_database_policy("admin")
        self.runtime.require_hardened("admin")
        with self.assertRaises(BudgetDenied):self.runtime.require_hardened("imposter")
        self.admin.set_enabled(True)
        with self.assertRaises(BudgetDenied):self.runtime.reserve("r","g","s","admin","scoped-proxy","openai/fixture")
        with self.assertRaises(BudgetDenied):self.runtime.reserve_authorized("g:1","g","s","admin","scoped-proxy","openai/fixture")
        for sql in ("INSERT INTO agents365_budget.reservations VALUES('r','x','x','g','s','a','scoped-proxy','m',0)",
                    "INSERT INTO agents365_budget.security_events VALUES('g',1,'x','broker_claimed','s','t','a','a','x',1)"):
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                with psycopg.connect(RUNTIME) as db:db.execute(sql)
        for table in ("reservations","outcomes","security_events","events","config","policy_v2"):
            with self.assertRaises(psycopg.Error):
                with psycopg.connect(ADMIN) as db:db.execute("TRUNCATE agents365_budget."+table+" CASCADE")
        from datetime import datetime,timezone,timedelta
        expiry=(datetime.now(timezone.utc)+timedelta(minutes=3)).isoformat(timespec="microseconds")
        s,session,a=map(subject_hash,("s","session","admin"))
        with self.assertRaises(BudgetDenied):self.runtime.append_audit_event("g","broker_claimed",s,session,"",a,expiry)
        self.runtime.append_audit_event("g","requested",s,session,s,"",expiry)
        with self.assertRaises(BudgetDenied):
            self.runtime.append_audit_event("g","approved",s,session,s,s,expiry)
        self.runtime.append_audit_event("g","approved",s,session,a,a,expiry)
        self.runtime.append_audit_event("g","run_started",s,session,s,a,expiry)
        self.runtime.append_audit_event("g","broker_claimed",s,session,"",a,expiry)
        def reserve(i):
            try:
                self.runtime.reserve_authorized("g:"+str(i),"g","s","admin","scoped-proxy","openai/fixture")
                return 1
            except BudgetDenied:return 0
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(reserve,[1,2,1,2,3,4,1,2])),2)
        self.assertEqual(self.runtime.summary()["calls_reserved"],2)
        self.runtime.append_audit_event("g","revoked",s,session,a,a,expiry)
        with self.assertRaises(BudgetDenied):
            self.runtime.reserve_authorized("g:1","g","s","admin","scoped-proxy","openai/fixture")
        with self.assertRaises(BudgetDenied):self.runtime.append_audit_event("g","approved",s,session,a,a,expiry)
        self.assertEqual(self.runtime.summary()["calls_reserved"],2)
    def test_split_authority_runtime_cannot_decide(self):
        import time
        from unittest.mock import patch
        from access_policy import AccessPolicy,Principal,Denied
        from financial_policy import subject_hash
        from security_audit import AuditStore
        from approval_operator import ApprovalOperator
        from psycopg.conninfo import make_conninfo
        with psycopg.connect(ADMIN) as db:
            db.execute("DO $test$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='agents365_budget_approver') THEN CREATE ROLE agents365_budget_approver LOGIN PASSWORD 'ci-approver-only'; END IF; END; $test$")
        approver_dsn=make_conninfo(RUNTIME,user="agents365_budget_approver",password="ci-approver-only")
        self.admin.install_security_audit()
        self.admin.install_database_policy("admin")
        with self.assertRaises(BudgetDenied):self.runtime.require_split_authority()
        self.admin.install_separate_authority()
        self.runtime.require_split_authority()
        self.admin.set_enabled(True)
        operator=ApprovalOperator(PostgresLedger(approver_dsn,self.admin.identity,require_tls=False))
        u=Principal("user","u@example.invalid",time.time()+600)
        a=Principal("admin","a@example.invalid",time.time()+600)
        policy=AccessPolicy(lambda:AuditStore(self.runtime))
        with patch.dict(os.environ,{"AGENTS365_SUPER_ADMIN_EMAIL":a.email,"AGENTS365_SUPER_ADMIN_SUB":a.subject}):
            rid=policy.request(u,"session")
            with self.assertRaises(Denied):policy.decide(a,rid,True)
            self.assertEqual(policy.status(u,"session",rid),"pending")
            with self.assertRaises(BudgetDenied):ApprovalOperator(self.runtime).decide(rid,subject_hash("user"),"approved")
            self.assertEqual(operator.pending()[0]["grant_id"],rid)
            with self.runtime.tx() as (db,c):
                from datetime import datetime,timedelta
                expiry=(datetime.fromisoformat(self.runtime.stamp(db))+timedelta(minutes=2)).isoformat(timespec="microseconds")
            with self.assertRaises(BudgetDenied):
                self.runtime.append_audit_event(rid,"approved",subject_hash("user"),subject_hash("session"),subject_hash("admin"),subject_hash("admin"),expiry)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                with psycopg.connect(RUNTIME) as db:db.execute("SET ROLE agents365_budget_approver")
            with self.assertRaises(BudgetDenied):operator.decide(rid,subject_hash("wrong"),"approved")
            operator.decide(rid,subject_hash("user"),"approved")
            self.assertEqual(policy.status(u,"session",rid),"approved")
            with self.assertRaises(Denied):
                with policy.activate(u,"other-session",rid):pass
            with policy.activate(u,"session",rid):
                policy.claim()
                self.runtime.reserve_authorized(rid+":1",rid,"user","admin","scoped-proxy","openai/fixture")
                with self.assertRaises(BudgetDenied):
                    operator.ledger.reserve_authorized(rid+":2",rid,"user","admin","scoped-proxy","openai/fixture")
                operator.decide(rid,subject_hash("user"),"revoked")
                self.assertFalse(policy.valid(rid))
                with self.assertRaises(BudgetDenied):
                    self.runtime.reserve_authorized(rid+":2",rid,"user","admin","scoped-proxy","openai/fixture")
            with self.assertRaises(Denied):
                with policy.activate(u,"session",rid):pass
        self.assertEqual(self.runtime.summary()["calls_reserved"],1)
    def test_user_grant_and_route(self):
        self.admin.set_enabled(True)
        for i in range(2):self.runtime.reserve("r"+str(i),"g","same","admin","scoped-proxy","fixture")
        with self.assertRaises(BudgetDenied):self.runtime.reserve("r3","new","same","admin","scoped-proxy","fixture")
        with self.assertRaises(BudgetDenied):self.runtime.reserve("r4","g","different","admin","scoped-proxy","fixture")
        with self.assertRaises(BudgetDenied):self.runtime.reserve("r5","new","different","admin","openrouter-free","fixture")

if __name__=="__main__":unittest.main()
