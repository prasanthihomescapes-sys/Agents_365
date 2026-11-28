"""Host-side demo authorization. Browser input and worker payloads are not identities."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
import logging
import os
import secrets
import threading
import time

class Denied(RuntimeError): pass

@dataclass(frozen=True)
class Principal:
    subject: str
    email: str
    expires: float

def verified_principal(claims,logged_in):
    # Only call with Streamlit's verified OIDC identity, never form/query data.
    if not logged_in or claims.get("iss") not in ("https://accounts.google.com","accounts.google.com"):
        return None
    sub=claims.get("sub")
    email=claims.get("email")
    exp=claims.get("exp")
    if (claims.get("email_verified") is not True or not isinstance(sub,str) or not sub or
        len(sub)>255 or not isinstance(email,str) or not email or len(email)>320 or
        type(exp) not in (int,float) or not time.time()<exp<time.time()+86400):
        return None
    return Principal(sub,email.casefold(),float(exp))

def authenticated(principal):
    return isinstance(principal,Principal) and principal.expires>time.time()

def administrator(principal):
    email=os.getenv("AGENTS365_SUPER_ADMIN_EMAIL","").strip().casefold()
    subject=os.getenv("AGENTS365_SUPER_ADMIN_SUB","").strip()
    return bool(authenticated(principal) and email and principal.email==email and
                (not subject or principal.subject==subject))

class AccessPolicy:
    def __init__(self,audit_factory=None):
        self.audit_factory=audit_factory
        self.lock=threading.RLock()
        self.records={}
        self.context=ContextVar("agents365_live_grant",default=None)
    def audit(self,action,row,actor=None):
        if self.audit_factory:
            try:self.audit_factory().append(action,row,actor)
            except Exception as exc:
                # Never allow an unrecorded transition to authorize inference.
                row["state"]="revoked"
                logging.getLogger("agents365.security").error("Durable authorization audit unavailable")
                raise Denied("Durable authorization audit unavailable") from exc
        # Opaque request ID + hashed issuer subject only; never secrets, email or prompt.
        subject=hashlib.sha256(row["subject"].encode()).hexdigest()[:16]
        logging.getLogger("agents365.security").warning("policy event=%s request=%s subject=%s",action,row["id"],subject)
    def expire(self):
        now=time.time()
        for row in self.records.values():
            if row["state"] in ("pending","approved","running","claimed") and row["expires"]<=now:
                row["state"]="expired"
                try:self.audit("expired",row)
                except Denied:pass  # Local state already fails closed.
    def request(self,principal,session):
        if not authenticated(principal) or not session:raise Denied("Verified sign-in required")
        with self.lock:
            self.expire()
            for row in self.records.values():
                if row["subject"]==principal.subject and row["state"] in ("pending","approved","running","claimed"):
                    if row["session"]==session:return row["id"]
                    raise Denied("An active request already exists")
            if len(self.records)>=100:
                # Bounded state: remove closed records first; never evict active grants.
                for key in list(self.records):
                    if self.records[key]["state"] in ("used","rejected","revoked","expired"):
                        del self.records[key]
                        if len(self.records)<100:break
            if len(self.records)>=100:raise Denied("Request queue full")
            rid=secrets.token_urlsafe(18)
            row={"id":rid,"subject":principal.subject,"email":principal.email,"session":session,
                 "state":"pending","expires":min(principal.expires,time.time()+900)}
            self.records[rid]=row;self.audit("requested",row,principal.subject)
            return rid
    def sync_external(self,row):
        if not self.audit_factory or row["state"] not in ("pending","approved"):return
        try:
            store=self.audit_factory()
            decision=store.external_decision(row) if hasattr(store,"external_decision") else None
            if decision is None:return
            state,admin,expiry=decision
            if state=="approved":
                row["approver"]=admin
                row["expires"]=min(row["expires"],expiry)
            row["state"]=state
        except Exception:
            row["state"]="revoked"
    def require_local_decision(self):
        if self.audit_factory:
            try:
                store=self.audit_factory()
                external=hasattr(store,"external_mode") and store.external_mode()
            except Exception as exc:
                raise Denied("Approval policy unavailable") from exc
            if external:raise Denied("Use separate trusted approval operator")
    def decide(self,admin,rid,approve):
        if not administrator(admin) or type(approve) is not bool:raise Denied("Super-admin approval required")
        self.require_local_decision()
        with self.lock:
            self.expire()
            row=self.records.get(rid)
            if not row or row["state"]!="pending":raise Denied("Request no longer pending")
            row["state"]="approved" if approve else "rejected"
            row["approver"]=admin.subject
            row["expires"]=min(row["expires"],time.time()+300)
            self.audit(row["state"],row,admin.subject)
    def revoke(self,admin,rid):
        if not administrator(admin):raise Denied("Super-admin required")
        self.require_local_decision()
        with self.lock:
            row=self.records.get(rid)
            if not row or row["state"] not in ("pending","approved","running","claimed"):raise Denied("Request not active")
            row["state"]="revoked";self.audit("revoked",row,admin.subject)
    def pending(self,admin):
        if not administrator(admin):raise Denied("Super-admin required")
        with self.lock:
            self.expire()
            return [{k:r[k] for k in ("id","email","state","expires")} for r in self.records.values()
                    if r["state"] in ("pending","approved","running","claimed")]
    def status(self,principal,session,rid):
        if not authenticated(principal):return None
        with self.lock:
            self.expire()
            row=self.records.get(rid)
            if row and row["subject"]==principal.subject and row["session"]==session:
                self.sync_external(row)
                return row["state"]
            return None
    def logout(self,principal,session):
        if not isinstance(principal,Principal):return
        with self.lock:
            for row in self.records.values():
                if row["subject"]==principal.subject and row["session"]==session and row["state"] in ("pending","approved","running","claimed"):
                    row["state"]="revoked"
                    try:self.audit("logout_revoked",row,principal.subject)
                    except Denied:pass  # Logout still revokes local capability.
    @contextmanager
    def activate(self,principal,session,rid):
        if not authenticated(principal):raise Denied("Verified sign-in required")
        with self.lock:
            self.expire()
            row=self.records.get(rid)
            if row and row["subject"]==principal.subject and row["session"]==session:self.sync_external(row)
            if not row or row["subject"]!=principal.subject or row["session"]!=session or row["state"]!="approved" or row["expires"]<=time.time():
                raise Denied("Single-use approved grant required")
            row["state"]="running"
            row["expires"]=min(row["expires"],principal.expires)
            self.audit("run_started",row,principal.subject)
        ctx=self.context.set(rid)
        try:yield
        finally:
            self.context.reset(ctx)
            with self.lock:
                if row["state"] in ("running","claimed"):
                    row["state"]="used"
                    try:self.audit("used",row)
                    except Denied:pass  # Never restore a consumed local grant.
    def claim(self):
        # Called by the host broker, not the browser. A payload flag is not permission.
        rid=self.context.get()
        with self.lock:
            self.expire()
            row=self.records.get(rid)
            if not row or row["state"]!="running":raise Denied("No authorized live invocation")
            row["state"]="claimed";self.audit("broker_claimed",row)
            return rid
    def grant_details(self,rid):
        with self.lock:
            self.expire()
            row=self.records.get(rid)
            if not row or row["state"]!="claimed" or not row.get("approver"):
                raise Denied("No valid approved grant")
            return row["subject"],row["approver"]
    def valid(self,rid):
        with self.lock:
            self.expire()
            row=self.records.get(rid)
            if not row or row["state"]!="claimed":return False
            if self.audit_factory:
                try:return self.audit_factory().claimed(row)
                except Exception:
                    row["state"]="revoked"
                    return False
            return True

from security_audit import configured_audit
POLICY=AccessPolicy(configured_audit)
