"""Deterministic signal ingress with persistent replay-safe routing."""
import json
import time
from core import Orchestrator, fingerprint, encode, _VerifiedEligibility
from domain_contracts import registry, SPECS
from pathlib import Path
import hashlib

class Client:
    def __init__(self,root,client,edition):
        self.root=Path(root)
        self.client=client
        self.edition=edition
        self.domains={}
        for domain in ("personal","business"):
            reg=registry(edition,domain)
            if not reg.entries: continue
            o=Orchestrator(self.root/domain/"state.db",client+"-"+domain,reg)
            o.db.execute("""CREATE TABLE IF NOT EXISTS signals (
                id TEXT PRIMARY KEY, source TEXT NOT NULL, occurrence TEXT NOT NULL,
                digest TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
                task_id INTEGER, created REAL NOT NULL)""")
            self.domains[domain]=o

    def close(self):
        for o in self.domains.values():o.db.close()

    def publish(self,domain,source,occurrence,kind,payload):
        if domain not in self.domains or not source or not occurrence:
            raise ValueError("Authorized domain, source and business occurrence required")
        o=self.domains[domain]
        candidates=o.registry.eligible(kind,payload)
        if not candidates:raise ValueError("Signal not allowed in this domain or edition")
        encoded=encode(payload)
        if len(encoded.encode())>100000:raise ValueError("Signal too large")
        # Inputs are trusted owner-supplied records. Reject repeated business entity IDs.
        for value in payload.values():
            if isinstance(value,list) and all(isinstance(x,dict) and "id" in x for x in value):
                if len({x["id"] for x in value})!=len(value):raise ValueError("Duplicate entity IDs")
        sid=fingerprint([domain,source,occurrence,kind])
        digest=hashlib.sha256(encoded.encode()).hexdigest()
        schema_digest=o.registry.input_schema_digest(kind)
        with o.tx():
            old=o.db.execute("SELECT digest FROM signals WHERE id=?",(sid,)).fetchone()
            if old and old[0]!=digest:raise ValueError("Signal occurrence reused with changed payload")
            o.db.execute("INSERT OR IGNORE INTO signals VALUES (?,?,?,?,?,?,NULL,?)",
                (sid,source,occurrence,digest,kind,encoded,time.time()))
        verified=_VerifiedEligibility(o.registry,kind,digest,tuple(candidates),schema_digest,payload,encoded)
        return self.dispatch(domain,sid,_verified=verified)

    def dispatch(self,domain,sid,_verified=None):
        o=self.domains[domain]
        s=o.db.execute("SELECT * FROM signals WHERE id=?",(sid,)).fetchone()
        if not s:raise ValueError("Unknown signal")
        if s["task_id"] is not None:return s["task_id"]
        # Recoverable two-transaction handoff: submission idempotency survives a crash.
        if (isinstance(_verified,_VerifiedEligibility)
            and _verified.registry is o.registry
            and _verified.kind==s["kind"]
            and _verified.payload_digest==s["digest"]
            and _verified.schema_digest==o.registry.input_schema_digest(s["kind"])):
            payload=_verified.payload
            token=_verified
        else:
            payload=json.loads(s["payload"])
            token=None
        t=o.submit(s["kind"],payload,"signal:"+sid,occurrence=sid,_verified=token)
        with o.tx():
            o.db.execute("UPDATE signals SET task_id=? WHERE id=?",(t,sid))
        return t

    def recover(self):
        for d,o in self.domains.items():
            for row in o.db.execute("SELECT id FROM signals WHERE task_id IS NULL").fetchall():
                self.dispatch(d,row[0])
