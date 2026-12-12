"""Deterministic signal ingress with persistent replay-safe routing."""
import hashlib
import json
import time
from core import Orchestrator, fingerprint, encode
from domain_contracts import registry, SPECS
from pathlib import Path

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
        if not o.registry.eligible(kind,payload):raise ValueError("Signal not allowed in this domain or edition")
        encoded=encode(payload)
        encoded_bytes=encoded.encode()
        if len(encoded_bytes)>100000:raise ValueError("Signal too large")
        # Inputs are trusted owner-supplied records. Reject repeated business entity IDs.
        for value in payload.values():
            if isinstance(value,list) and all(isinstance(x,dict) and "id" in x for x in value):
                if len({x["id"] for x in value})!=len(value):raise ValueError("Duplicate entity IDs")
        sid=fingerprint([domain,source,occurrence,kind])
        digest=hashlib.sha256(encoded_bytes).hexdigest()
        with o.tx():
            old=o.db.execute("SELECT digest,task_id FROM signals WHERE id=?",(sid,)).fetchone()
            if old:
                if old["digest"]!=digest:raise ValueError("Signal occurrence reused with changed payload")
                if old["task_id"] is not None:return old["task_id"]
            else:
                o.db.execute("INSERT OR IGNORE INTO signals VALUES (?,?,?,?,?,?,NULL,?)",
                    (sid,source,occurrence,digest,kind,encoded,time.time()))
        return self.dispatch(domain,sid,kind=kind,payload=payload,encoded_payload=encoded)

    def dispatch(self,domain,sid,kind=None,payload=None,encoded_payload=None):
        o=self.domains[domain]
        if kind is None or payload is None:
            s=o.db.execute("SELECT kind,payload,task_id FROM signals WHERE id=?",(sid,)).fetchone()
            if not s:raise ValueError("Unknown signal")
            if s["task_id"] is not None:return s["task_id"]
            kind=s["kind"]
            payload=json.loads(s["payload"])
        # Recoverable two-transaction handoff: submission idempotency survives a crash.
        t=o.submit(kind,payload,"signal:"+sid,occurrence=sid,encoded_payload=encoded_payload)
        with o.tx():
            o.db.execute("UPDATE signals SET task_id=? WHERE id=?",(t,sid))
        return t

    def recover(self):
        for d,o in self.domains.items():
            for row in o.db.execute("SELECT id FROM signals WHERE task_id IS NULL").fetchall():
                self.dispatch(d,row[0])
