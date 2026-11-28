"""PostgreSQL financial ledger; operator-only bootstrap, no runtime DDL."""
from contextlib import contextmanager
import argparse
import json
import os
import re
import uuid
from pathlib import Path
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from financial_policy import Ledger,BudgetDenied,SCHEMA_VERSION,validate_limits,subject_hash

LOCK_ID=365001002
SCHEMA="agents365_budget"

class Row(dict):
    def __getitem__(self,key):
        if isinstance(key,int):return tuple(self.values())[key]
        return super().__getitem__(key)

class Result:
    def __init__(self,cursor):self.cursor=cursor
    def fetchone(self):
        row=self.cursor.fetchone()
        return Row(row) if row is not None else None

class DB:
    """Adapt only constant internal SQL from Ledger, never user-provided SQL."""
    def __init__(self,conn):self.conn=conn
    def execute(self,sql,args=()):
        return Result(self.conn.execute(sql.replace("?","%s"),args))

def connect(dsn,require_tls=True):
    if not isinstance(dsn,str) or not dsn:raise BudgetDenied("External ledger not configured")
    try:
        opts=conninfo_to_dict(dsn)
        if require_tls and opts.get("sslmode")!="verify-full":
            raise BudgetDenied("PostgreSQL requires TLS verify-full")
        if any(k in opts for k in ("options","service","servicefile","hostaddr")):
            raise BudgetDenied("Unsupported connection options")
        return psycopg.connect(dsn,connect_timeout=5,row_factory=dict_row)
    except (psycopg.Error,ValueError) as exc:
        raise BudgetDenied("External ledger unavailable") from exc

def lock(conn):
    # Fresh snapshots after the shared lock are mandatory for concurrent admissions.
    conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    conn.execute("SET LOCAL synchronous_commit = on")
    conn.execute("SET LOCAL statement_timeout = '5s'")
    conn.execute("SET LOCAL lock_timeout = '3s'")
    conn.execute("SET LOCAL search_path TO pg_catalog, agents365_budget, pg_temp")
    conn.execute("SELECT pg_catalog.pg_advisory_xact_lock(%s)",(LOCK_ID,))

class PostgresLedger(Ledger):
    def __init__(self,dsn,identity,*,require_tls=True):
        if not re.fullmatch(r"[a-f0-9]{32}",identity or ""):
            raise BudgetDenied("Invalid ledger identity")
        self.dsn=dsn;self.identity=identity;self.require_tls=require_tls
    @contextmanager
    def tx(self):
        conn=connect(self.dsn,self.require_tls)
        try:
            with conn.transaction():
                lock(conn)
                row=conn.execute("SELECT * FROM agents365_budget.config WHERE slot=1").fetchone()
                if not row or row["identity"]!=self.identity or row["schema_version"] not in (SCHEMA_VERSION,2):
                    raise BudgetDenied("Ledger identity or schema mismatch")
                yield DB(conn),Row(row)
        except psycopg.Error as exc:
            raise BudgetDenied("External ledger transaction failed") from exc
        finally:conn.close()
    def install_security_audit(self):
        with self.tx() as (db,c):
            db.conn.execute((Path(__file__).with_name("sql")/"security_audit.sql").read_text())
    def install_database_policy(self,admin_subject):
        pin=subject_hash(admin_subject)
        with self.tx() as (db,c):
            if c["enabled"] or c["schema_version"]!=1:
                raise BudgetDenied("Disable version 1 ledger before migration")
            # Refuse existing history that predates the pinned DB policy; no deletion.
            if db.execute("SELECT 1 FROM security_events LIMIT 1").fetchone():
                raise BudgetDenied("Existing authorization history requires reviewed migration")
            if db.execute("SELECT 1 FROM reservations LIMIT 1").fetchone():
                raise BudgetDenied("Existing financial history requires reviewed migration")
            db.conn.execute((Path(__file__).with_name("sql")/"database_policy_v2.sql").read_text())
            db.execute("INSERT INTO agents365_budget.policy_v2(slot,admin_hash) VALUES(1,?)",(pin,))
            db.execute("INSERT INTO events(at,action,actor) VALUES(?,?,?)",(self.stamp(db),"database_policy_v2_installed","local-operator"))
    def require_hardened(self,admin_subject):
        with self.tx() as (db,c):
            if c["schema_version"]!=2:raise BudgetDenied("Database policy migration required")
            pin=db.execute("SELECT admin_hash FROM agents365_budget.policy_v2 WHERE slot=1").fetchone()
            if not pin or pin["admin_hash"]!=subject_hash(admin_subject):
                raise BudgetDenied("Database administrator pin mismatch")
    def install_separate_authority(self):
        with self.tx() as (db,c):
            if c["enabled"] or c["schema_version"]!=2:
                raise BudgetDenied("Disable version 2 ledger before authority migration")
            if db.execute("SELECT 1 FROM security_events LIMIT 1").fetchone() or db.execute("SELECT 1 FROM reservations LIMIT 1").fetchone():
                raise BudgetDenied("Existing history requires reviewed migration")
            db.conn.execute((Path(__file__).with_name("sql")/"separate_authority.sql").read_text())
            db.execute("INSERT INTO events(at,action,actor) VALUES(?,?,?)",(self.stamp(db),"separate_authority_installed","local-operator"))
    def split_mode(self,db):
        return bool(db.execute("SELECT to_regclass('agents365_budget.authority_v1') IS NOT NULL").fetchone()[0])
    def require_split_authority(self):
        with self.tx() as (db,c):
            if c["schema_version"]!=2 or not self.split_mode(db):
                raise BudgetDenied("Separate approval migration required")
            if not db.execute("SELECT 1 FROM authority_v1 WHERE slot=1").fetchone():
                raise BudgetDenied("Separate approval policy missing")
            check=db.execute("""SELECT session_user='agents365_budget_runtime'
              AND NOT pg_has_role(session_user,'agents365_budget_approver','MEMBER')
              AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND
                (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication))
              AND NOT EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname=session_user)
              AND EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='agents365_budget.security_events'::regclass
                AND tgname='authority_split' AND tgenabled IN ('O','A'))""").fetchone()
            if not check or not check[0]:raise BudgetDenied("Unsafe public database role or approval policy")
    def append_audit_event(self,grant,action,subject,session,actor,approver,expiry):
        with self.tx() as (db,c):
            if c["schema_version"]!=2:raise BudgetDenied("Database policy migration required")
            db.execute("SELECT agents365_budget.append_security_event(?,?,?,?,?,?,?,?)",
                (self.identity,grant,action,subject,session,actor,approver,expiry))
    def reserve_authorized(self,request_id,grant,subject,approver,route,model):
        with self.tx() as (db,c):
            if c["schema_version"]!=2:raise BudgetDenied("Database policy migration required")
            row=db.execute("SELECT agents365_budget.reserve_authorized(?,?,?,?,?,?,?)",
                (self.identity,request_id,grant,subject_hash(subject),subject_hash(approver),route,model)).fetchone()
            if not row or row[0]!=request_id:raise BudgetDenied("Reservation rejected")
        return request_id
    def reserve(self,request_id,grant,subject,approver,route,model):
        # Legacy fixture ledger only. Version 2 uses database-enforced authorization.
        with self.tx() as (db,c):
            if c["schema_version"]!=1:raise BudgetDenied("Authorized reservation required")
        return super().reserve(request_id,grant,subject,approver,route,model)
    def stamp(self,db):
        return db.execute("SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS.US') || '+00:00'").fetchone()[0]
    def stop_overrun(self,db):
        db.execute("SELECT agents365_budget.stop_overrun()")
    @classmethod
    def initialize(cls,dsn,*,daily_calls,lifetime_calls,per_call_microusd,daily_microusd,lifetime_microusd,route,require_tls=True):
        validate_limits(daily_calls,lifetime_calls,per_call_microusd,daily_microusd,lifetime_microusd,route)
        identity=uuid.uuid4().hex
        conn=connect(dsn,require_tls)
        try:
            with conn.transaction():
                lock(conn)
                # CREATE SCHEMA deliberately fails if it exists. No automatic reset.
                conn.execute((Path(__file__).with_name("sql")/"financial_policy.sql").read_text())
                conn.execute("INSERT INTO agents365_budget.config(slot,identity,route,daily_calls,lifetime_calls,per_call_microusd,daily_microusd,lifetime_microusd,enabled,schema_version) VALUES(1,%s,%s,%s,%s,%s,%s,%s,0,%s)",
                    (identity,route,daily_calls,lifetime_calls,per_call_microusd,daily_microusd,lifetime_microusd,SCHEMA_VERSION))
                conn.execute("INSERT INTO agents365_budget.events(at,action,actor) VALUES(%s,%s,%s)",
                    (cls(dsn,identity,require_tls=require_tls).stamp(DB(conn)),"initialized","local-operator"))
        except psycopg.Error as exc:
            raise BudgetDenied("External ledger initialization failed; never reset an existing schema") from exc
        finally:conn.close()
        return cls(dsn,identity,require_tls=require_tls)

def main():
    p=argparse.ArgumentParser(description="Trusted database operator; DSN from environment only")
    sub=p.add_subparsers(dest="command",required=True)
    init=sub.add_parser("init")
    init.add_argument("--route",choices=("openrouter-free","scoped-proxy"),required=True)
    for field in ("daily-calls","lifetime-calls","per-call-microusd","daily-microusd","lifetime-microusd"):
        init.add_argument("--"+field,type=int,required=True)
    for name in ("status","enable","disable","install-security-audit","install-database-policy","install-separate-authority"):
        cmd=sub.add_parser(name);cmd.add_argument("--identity",required=True)
    a=p.parse_args()
    dsn=os.getenv("AGENTS365_BUDGET_ADMIN_DSN","")
    if a.command=="init":
        ledger=PostgresLedger.initialize(dsn,route=a.route,daily_calls=a.daily_calls,lifetime_calls=a.lifetime_calls,
            per_call_microusd=a.per_call_microusd,daily_microusd=a.daily_microusd,lifetime_microusd=a.lifetime_microusd)
        print(json.dumps({"ledger_identity":ledger.identity,**ledger.summary()}))
    else:
        ledger=PostgresLedger(dsn,a.identity)
        if a.command=="install-security-audit":ledger.install_security_audit()
        elif a.command=="install-database-policy":ledger.install_database_policy(os.getenv("AGENTS365_SUPER_ADMIN_SUB","").strip())
        elif a.command=="install-separate-authority":ledger.install_separate_authority()
        elif a.command!="status":ledger.set_enabled(a.command=="enable")
        print(json.dumps(ledger.summary()))
if __name__=="__main__":main()
