"""Single-host durable financial admission; no implicit database creation or refunds."""
from contextlib import contextmanager
from datetime import datetime,timezone
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import uuid

class BudgetDenied(RuntimeError): pass

SCHEMA_VERSION=1
MAX_DAILY_CALLS=8
MAX_SUBJECT_CALLS=2
MAX_GRANT_CALLS=2
MAX_INTEGER=10**12

def now():
    return datetime.now(timezone.utc).isoformat()

def subject_hash(value):
    if not isinstance(value,str) or not value:raise BudgetDenied("Missing verified identity")
    return hashlib.sha256(value.encode()).hexdigest()

def integer(value):
    return type(value) is int and 0<=value<=MAX_INTEGER

def validate_limits(daily_calls,lifetime_calls,per_call_microusd,daily_microusd,lifetime_microusd,route):
    if not all(integer(v) for v in (daily_calls,lifetime_calls,per_call_microusd,daily_microusd,lifetime_microusd)):
        raise BudgetDenied("Invalid limit")
    if not 1<=daily_calls<=MAX_DAILY_CALLS or lifetime_calls<daily_calls:
        raise BudgetDenied("Invalid call limit")
    if not per_call_microusd<=daily_microusd<=lifetime_microusd:
        raise BudgetDenied("Invalid monetary limits")
    if route=="openrouter-free":
        if any((per_call_microusd,daily_microusd,lifetime_microusd)):
            raise BudgetDenied("Free route must use zero monetary limits")
    elif route=="scoped-proxy":
        if per_call_microusd<=0:raise BudgetDenied("Proxy requires a conservative positive charge bound")
    else:raise BudgetDenied("Unknown route")

class Ledger:
    def __init__(self,path,identity):
        self.path=Path(path)
        self.identity=identity
        if not self.path.is_absolute() or not re.fullmatch(r"[a-f0-9]{32}",identity or ""):
            raise BudgetDenied("Invalid ledger configuration")
    @contextmanager
    def tx(self):
        conn=None
        try:
            info=self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise BudgetDenied("Ledger must be a private regular file")
            conn=sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,timeout=3,isolation_level=None)
            conn.row_factory=sqlite3.Row
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("PRAGMA user_version").fetchone()[0]!=SCHEMA_VERSION:
                raise BudgetDenied("Ledger schema mismatch")
            config=conn.execute("SELECT * FROM config WHERE slot=1").fetchone()
            if not config or config["identity"]!=self.identity:
                raise BudgetDenied("Ledger identity mismatch")
            yield conn,config
            conn.execute("COMMIT")
        except (OSError,sqlite3.Error) as exc:
            if conn and conn.in_transaction:conn.rollback()
            raise BudgetDenied("Financial ledger unavailable") from exc
        except BaseException:
            if conn and conn.in_transaction:conn.rollback()
            raise
        finally:
            if conn:conn.close()
    @classmethod
    def initialize(cls,path,*,daily_calls,lifetime_calls,per_call_microusd,daily_microusd,lifetime_microusd,route):
        path=Path(path)
        if not path.is_absolute() or not path.parent.is_dir():
            raise BudgetDenied("Use an existing private persistent directory")
        validate_limits(daily_calls,lifetime_calls,per_call_microusd,daily_microusd,lifetime_microusd,route)
        identity=uuid.uuid4().hex
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        os.close(fd)
        db=sqlite3.connect(path)
        try:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            PRAGMA user_version=1;
            CREATE TABLE config(slot INTEGER PRIMARY KEY CHECK(slot=1),identity TEXT NOT NULL,
              route TEXT NOT NULL,daily_calls INTEGER NOT NULL,lifetime_calls INTEGER NOT NULL,
              per_call_microusd INTEGER NOT NULL,daily_microusd INTEGER NOT NULL,lifetime_microusd INTEGER NOT NULL,
              enabled INTEGER NOT NULL CHECK(enabled IN(0,1)));
            CREATE TABLE reservations(id TEXT PRIMARY KEY,at TEXT NOT NULL,day TEXT NOT NULL,
              grant_id TEXT NOT NULL,subject TEXT NOT NULL,approver TEXT NOT NULL,
              route TEXT NOT NULL,model TEXT NOT NULL,reserved_microusd INTEGER NOT NULL CHECK(reserved_microusd>=0));
            CREATE INDEX reservations_day ON reservations(day,subject);
            CREATE INDEX reservations_grant ON reservations(grant_id);
            CREATE TABLE outcomes(reservation_id TEXT PRIMARY KEY REFERENCES reservations(id),at TEXT NOT NULL,
              status TEXT NOT NULL CHECK(status IN('returned','uncertain','discarded')),
              prompt_tokens INTEGER,completion_tokens INTEGER,reported_microusd INTEGER);
            CREATE TABLE events(id INTEGER PRIMARY KEY,at TEXT NOT NULL,action TEXT NOT NULL,actor TEXT NOT NULL);
            CREATE TRIGGER reservation_no_update BEFORE UPDATE ON reservations BEGIN SELECT RAISE(ABORT,'immutable reservation'); END;
            CREATE TRIGGER reservation_no_delete BEFORE DELETE ON reservations BEGIN SELECT RAISE(ABORT,'immutable reservation'); END;
            CREATE TRIGGER outcome_no_update BEFORE UPDATE ON outcomes BEGIN SELECT RAISE(ABORT,'immutable outcome'); END;
            CREATE TRIGGER outcome_no_delete BEFORE DELETE ON outcomes BEGIN SELECT RAISE(ABORT,'immutable outcome'); END;
            CREATE TRIGGER event_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'immutable event'); END;
            CREATE TRIGGER event_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'immutable event'); END;
            CREATE TRIGGER config_no_delete BEFORE DELETE ON config BEGIN SELECT RAISE(ABORT,'immutable config'); END;
            CREATE TRIGGER config_limits_immutable BEFORE UPDATE ON config
            WHEN NEW.identity!=OLD.identity OR NEW.route!=OLD.route OR NEW.daily_calls!=OLD.daily_calls
              OR NEW.lifetime_calls!=OLD.lifetime_calls OR NEW.per_call_microusd!=OLD.per_call_microusd
              OR NEW.daily_microusd!=OLD.daily_microusd OR NEW.lifetime_microusd!=OLD.lifetime_microusd
            BEGIN SELECT RAISE(ABORT,'immutable limits'); END;
            """)
            db.execute("INSERT INTO config VALUES(1,?,?,?,?,?,?,?,0)",(identity,route,daily_calls,lifetime_calls,per_call_microusd,daily_microusd,lifetime_microusd))
            db.execute("INSERT INTO events(at,action,actor) VALUES(?,?,?)",(now(),"initialized","local-operator"))
            db.commit()
        finally:db.close()
        return cls(path,identity)
    def ready(self,route):
        with self.tx() as (_,c):
            return bool(c["enabled"] and c["route"]==route)
    def set_enabled(self,enabled):
        if type(enabled) is not bool:raise BudgetDenied("Invalid control")
        with self.tx() as (db,c):
            db.execute("UPDATE config SET enabled=? WHERE slot=1",(int(enabled),))
            db.execute("INSERT INTO events(at,action,actor) VALUES(?,?,?)",(now(),"enabled" if enabled else "disabled","local-operator"))
    def stamp(self,db):return now()
    def install_security_audit(self):
        with self.tx() as (db,c):
            for statement in (
                "CREATE TABLE security_events(grant_id TEXT NOT NULL,sequence INTEGER NOT NULL,at TEXT NOT NULL,action TEXT NOT NULL,subject TEXT NOT NULL,session TEXT NOT NULL,actor TEXT NOT NULL,approver TEXT NOT NULL,expires TEXT NOT NULL,version INTEGER NOT NULL,PRIMARY KEY(grant_id,sequence))",
                "CREATE TRIGGER security_no_update BEFORE UPDATE ON security_events BEGIN SELECT RAISE(ABORT,'immutable security history'); END",
                "CREATE TRIGGER security_no_delete BEFORE DELETE ON security_events BEGIN SELECT RAISE(ABORT,'immutable security history'); END"):
                db.execute(statement)
    def stop_overrun(self,db):
        db.execute("UPDATE config SET enabled=0 WHERE slot=1")
        db.execute("INSERT INTO events(at,action,actor) VALUES(?,?,?)",(self.stamp(db),"reported_bound_exceeded","system"))
    def reserve(self,request_id,grant,subject,approver,route,model):
        return self._reserve(request_id,grant,subject,approver,route,model,False)
    def reserve_authorized(self,request_id,grant,subject,approver,route,model):
        return self._reserve(request_id,grant,subject,approver,route,model,True)
    def _reserve(self,request_id,grant,subject,approver,route,model,require_authorization):
        if not all(isinstance(x,str) and 0<len(x)<=255 for x in (request_id,grant,route,model)):
            raise BudgetDenied("Invalid reservation identity")
        subject,approver=subject_hash(subject),subject_hash(approver)
        with self.tx() as (db,c):
            stamp=self.stamp(db);day=stamp[:10]
            if require_authorization:
                from security_audit import require_claim
                require_claim(db,grant,subject,approver,stamp)
            if not c["enabled"] or c["route"]!=route:raise BudgetDenied("Financial policy disabled or route mismatch")
            if db.execute("SELECT 1 FROM reservations WHERE id=?",(request_id,)).fetchone():
                raise BudgetDenied("Reservation already used; no replay")
            day_totals=db.execute("SELECT count(*) AS calls,coalesce(sum(reserved_microusd),0) AS amount FROM reservations WHERE day=?",(day,)).fetchone()
            daily,day_cost=day_totals["calls"],day_totals["amount"]
            all_totals=db.execute("SELECT count(*) AS calls,coalesce(sum(reserved_microusd),0) AS amount FROM reservations").fetchone()
            total,total_cost=all_totals["calls"],all_totals["amount"]
            person=db.execute("SELECT count(*) FROM reservations WHERE day=? AND subject=?",(day,subject)).fetchone()[0]
            grant_count=db.execute("SELECT count(*) FROM reservations WHERE grant_id=?",(grant,)).fetchone()[0]
            bound=c["per_call_microusd"]
            if (daily>=c["daily_calls"] or total>=c["lifetime_calls"] or person>=MAX_SUBJECT_CALLS or grant_count>=MAX_GRANT_CALLS
                or day_cost+bound>c["daily_microusd"] or total_cost+bound>c["lifetime_microusd"]):
                raise BudgetDenied("Financial quota exhausted")
            db.execute("INSERT INTO reservations VALUES(?,?,?,?,?,?,?,?,?)",
                (request_id,stamp,day,grant,subject,approver,route,model,bound))
        return request_id
    def finish(self,request_id,status,prompt_tokens=None,completion_tokens=None,reported_microusd=None):
        if status not in ("returned","uncertain","discarded"):raise BudgetDenied("Invalid outcome")
        if not all(x is None or integer(x) for x in (prompt_tokens,completion_tokens,reported_microusd)):
            raise BudgetDenied("Invalid usage metadata")
        exceeded=False
        with self.tx() as (db,c):
            row=db.execute("SELECT reserved_microusd FROM reservations WHERE id=?",(request_id,)).fetchone()
            if not row:raise BudgetDenied("Unknown reservation")
            db.execute("INSERT INTO outcomes VALUES(?,?,?,?,?,?)",(request_id,self.stamp(db),status,prompt_tokens,completion_tokens,reported_microusd))
            if reported_microusd is not None and reported_microusd>row[0]:
                exceeded=True
                self.stop_overrun(db)
        if exceeded:raise BudgetDenied("Provider reported charge above bound; ledger disabled")
    def summary(self):
        with self.tx() as (db,c):
            totals=db.execute("SELECT count(*) AS calls,coalesce(sum(reserved_microusd),0) AS amount FROM reservations").fetchone()
            total,reserved=totals["calls"],totals["amount"]
            uncertain=db.execute("SELECT count(*) FROM reservations r LEFT JOIN outcomes o ON o.reservation_id=r.id WHERE o.status IS NULL OR o.status='uncertain'").fetchone()[0]
            usage=db.execute("SELECT coalesce(sum(reported_microusd),0) AS amount,count(reported_microusd) AS calls FROM outcomes").fetchone()
            reported,reported_count=usage["amount"],usage["calls"]
            return {"enabled":bool(c["enabled"]),"route":c["route"],"calls_reserved":total,"reserved_microusd":int(reserved),
                "reported_microusd":int(reported),"reported_cost_count":reported_count,"uncertain_calls":uncertain,
                "daily_calls":c["daily_calls"],"lifetime_calls":c["lifetime_calls"],"lifetime_microusd":c["lifetime_microusd"]}

def configured():
    # This is operator attestation, not automatic verification of persistent storage.
    if os.getenv("AGENTS365_PERSISTENT_LEDGER_CONFIRMED")!="1":
        raise BudgetDenied("Persistent storage not confirmed")
    backend=os.getenv("AGENTS365_BUDGET_BACKEND","sqlite")
    identity=os.getenv("AGENTS365_BUDGET_LEDGER_ID","")
    if backend=="postgres":
        from postgres_budget import PostgresLedger
        return PostgresLedger(os.getenv("AGENTS365_BUDGET_POSTGRES_DSN",""),identity)
    if backend!="sqlite":raise BudgetDenied("Unknown budget backend")
    if os.getenv("RENDER")=="true":raise BudgetDenied("Hosted Render requires external ledger")
    return Ledger(os.getenv("AGENTS365_BUDGET_DB",""),identity)

def main():
    parser=argparse.ArgumentParser(description="Trusted local operator only; no automatic ledger reset")
    parser.add_argument("--path",required=True)
    sub=parser.add_subparsers(dest="command",required=True)
    init=sub.add_parser("init")
    init.add_argument("--route",choices=("openrouter-free","scoped-proxy"),required=True)
    for field in ("daily-calls","lifetime-calls","per-call-microusd","daily-microusd","lifetime-microusd"):
        init.add_argument("--"+field,type=int,required=True)
    for name in ("status","enable","disable","install-security-audit"):
        cmd=sub.add_parser(name);cmd.add_argument("--identity",required=True)
    a=parser.parse_args()
    if a.command=="init":
        ledger=Ledger.initialize(a.path,route=a.route,daily_calls=a.daily_calls,lifetime_calls=a.lifetime_calls,
            per_call_microusd=a.per_call_microusd,daily_microusd=a.daily_microusd,lifetime_microusd=a.lifetime_microusd)
        print(json.dumps({"ledger_identity":ledger.identity,**ledger.summary()}))
    else:
        ledger=Ledger(a.path,a.identity)
        if a.command=="install-security-audit":ledger.install_security_audit()
        elif a.command!="status":ledger.set_enabled(a.command=="enable")
        print(json.dumps(ledger.summary()))
if __name__=="__main__":main()
