"""Deterministic signal ingress with persistent replay-safe routing."""
import json
import time
from core import Orchestrator, fingerprint, encode
from domain_contracts import registry, SPECS
from local_model import require_local_model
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
        if kind=="executive.meeting" and not payload.get("demo") and payload.get("model"):
            require_local_model(payload["model"])
        if len(encode(payload).encode())>100000:raise ValueError("Signal too large")
        # Inputs are trusted owner-supplied records. Reject repeated business entity IDs.
        for value in payload.values():
            if isinstance(value,list) and all(isinstance(x,dict) and "id" in x for x in value):
                if len({x["id"] for x in value})!=len(value):raise ValueError("Duplicate entity IDs")
        sid=fingerprint([domain,source,occurrence,kind])
        digest=fingerprint(payload)
        with o.tx():
            old=o.db.execute("SELECT digest FROM signals WHERE id=?",(sid,)).fetchone()
            if old and old[0]!=digest:raise ValueError("Signal occurrence reused with changed payload")
            o.db.execute("INSERT OR IGNORE INTO signals VALUES (?,?,?,?,?,?,NULL,?)",
                (sid,source,occurrence,digest,kind,encode(payload),time.time()))
        return self.dispatch(domain,sid)

    def dispatch(self,domain,sid):
        o=self.domains[domain]
        s=o.db.execute("SELECT * FROM signals WHERE id=?",(sid,)).fetchone()
        if not s:raise ValueError("Unknown signal")
        if s["task_id"] is not None:return s["task_id"]
        # Recoverable two-transaction handoff: submission idempotency survives a crash.
        t=o.submit(s["kind"],json.loads(s["payload"]),"signal:"+sid,occurrence=sid)
        with o.tx():
            o.db.execute("UPDATE signals SET task_id=? WHERE id=?",(t,sid))
        return t

    def recover(self):
        for d,o in self.domains.items():
            for row in o.db.execute("SELECT id FROM signals WHERE task_id IS NULL").fetchall():
                self.dispatch(d,row[0])
