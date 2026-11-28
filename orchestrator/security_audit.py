"""Durable authorization evidence, with deliberately non-restorable browser grants."""
import hashlib
from financial_policy import BudgetDenied,subject_hash,configured

VERSION=1
ACTIVE={"requested","approved","run_started","broker_claimed"}
TERMINAL={"rejected","revoked","logout_revoked","expired","used"}
NEXT={None:{"requested"},"requested":{"approved","rejected","revoked","logout_revoked","expired"},
      "approved":{"run_started","revoked","logout_revoked","expired"},
      "run_started":{"broker_claimed","used","revoked","logout_revoked","expired"},
      "broker_claimed":{"used","revoked","logout_revoked","expired"}}

def session_hash(session):
    if not isinstance(session,str) or not session or len(session)>255:raise BudgetDenied("Invalid session")
    return hashlib.sha256(session.encode()).hexdigest()

def latest(db,grant):
    return db.execute("SELECT * FROM security_events WHERE grant_id=? ORDER BY sequence DESC LIMIT 1",(grant,)).fetchone()

def require_claim(db,grant,subject,approver,stamp):
    """Called inside the same serialized transaction as financial reservation."""
    row=latest(db,grant)
    if (not row or row["action"]!="broker_claimed" or row["subject"]!=subject or row["approver"]!=approver
        or row["version"]!=VERSION or row["expires"]<=stamp):
        raise BudgetDenied("No current durable authorization evidence")

class AuditStore:
    def __init__(self,ledger):self.ledger=ledger
    def append(self,action,row,actor=None):
        if action not in ACTIVE|TERMINAL:raise BudgetDenied("Unknown security transition")
        grant=row["id"]
        subject=subject_hash(row["subject"])
        session=session_hash(row["session"])
        approver=subject_hash(row["approver"]) if row.get("approver") else ""
        actor_hash=subject_hash(actor) if actor else ""
        from datetime import datetime,timezone
        expiry=datetime.fromtimestamp(row["expires"],timezone.utc).isoformat(timespec="microseconds")
        if hasattr(self.ledger,"append_audit_event"):
            self.ledger.append_audit_event(grant,action,subject,session,actor_hash,approver,expiry)
            return
        with self.ledger.tx() as (db,c):
            stamp=self.ledger.stamp(db)
            old=latest(db,grant)
            prev=old["action"] if old else None
            if action not in NEXT.get(prev,set()):raise BudgetDenied("Invalid durable security transition")
            if old and (old["subject"]!=subject or old["session"]!=session or old["version"]!=VERSION or
                        (old["approver"] and old["approver"]!=approver)):
                raise BudgetDenied("Authorization identity changed")
            if action in ("approved","rejected","revoked") and not actor_hash:
                raise BudgetDenied("Missing deciding actor")
            if action in ("approved","rejected") and actor_hash!=approver:
                raise BudgetDenied("Approver mismatch")
            if old and expiry>old["expires"]:raise BudgetDenied("Cannot extend authorization")
            if action in ACTIVE and expiry<=stamp:raise BudgetDenied("Authorization expired")
            sequence=(old["sequence"]+1) if old else 1
            db.execute("INSERT INTO security_events(grant_id,sequence,at,action,subject,session,actor,approver,expires,version) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (grant,sequence,stamp,action,subject,session,actor_hash,approver,expiry,VERSION))
    def claimed(self,row):
        with self.ledger.tx() as (db,c):
            try:
                require_claim(db,row["id"],subject_hash(row["subject"]),subject_hash(row["approver"]),self.ledger.stamp(db))
                return True
            except BudgetDenied:return False

def configured_audit():
    return AuditStore(configured())
