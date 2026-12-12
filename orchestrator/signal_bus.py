"""Single-domain deterministic signal ingress with signed capability tokens and replay-safe routing."""
import json
import time
from pathlib import Path

from auth import AuthError, DomainVerifier, Principal, SCOPE_PUBLISH, VALID_DOMAINS
from core import Orchestrator, encode, fingerprint
from domain_contracts import registry


class Client:
    """Single-domain runtime instance bound to exactly one domain ('personal' or 'business')."""

    def __init__(self, root, client, edition, domain, *, verifier, db_key, worker_runtime="oci"):
        if domain not in VALID_DOMAINS:
            raise ValueError(f"Single valid domain ('personal' or 'business') required; got {domain!r}")
        if not isinstance(verifier, DomainVerifier):
            raise AuthError("DomainVerifier required")
        if verifier.domain != domain or verifier.client != client:
            raise AuthError("Verifier client/domain does not match runtime binding")
        reg = registry(edition, domain, worker_runtime=worker_runtime)
        if not reg.entries:
            raise ValueError(f"Domain '{domain}' is not enabled for edition '{edition}'")

        self.root = Path(root)
        self.client = client
        self.edition = edition
        self.domain = domain
        self.verifier = verifier
        self.db_path = self.root / domain / "state.db"
        self.orchestrator = Orchestrator(
            self.db_path,
            client,
            reg,
            domain=domain,
            verifier=verifier,
            db_key=db_key,
        )
        self.orchestrator.db.execute(
            """CREATE TABLE IF NOT EXISTS signals (
                id TEXT PRIMARY KEY, source TEXT NOT NULL, principal_id TEXT NOT NULL,
                occurrence TEXT NOT NULL, digest TEXT NOT NULL, kind TEXT NOT NULL,
                payload TEXT NOT NULL, task_id INTEGER, created REAL NOT NULL)"""
        )

    def close(self):
        self.orchestrator.db.close()

    def _verify_publish_token(self, token, kind) -> Principal:
        if isinstance(token, Principal):
            return self.verifier.verify_principal(token, required_scope=SCOPE_PUBLISH, required_kind=kind)
        return self.verifier.verify(token, required_scope=SCOPE_PUBLISH, required_kind=kind)

    def publish(self, token, occurrence, kind, payload):
        principal = self._verify_publish_token(token, kind)
        source = principal.subject
        if not occurrence:
            raise ValueError("Business occurrence required")
        o = self.orchestrator
        if not o.registry.eligible(kind, payload):
            raise ValueError("Signal not allowed in this domain or edition")
        if len(encode(payload).encode()) > 100000:
            raise ValueError("Signal too large")
        # Inputs are authorized source records. Reject repeated business entity IDs.
        for value in payload.values():
            if isinstance(value, list) and all(isinstance(x, dict) and "id" in x for x in value):
                if len({x["id"] for x in value}) != len(value):
                    raise ValueError("Duplicate entity IDs")
        sid = fingerprint([self.domain, source, occurrence, kind])
        digest = fingerprint(payload)
        with o.tx():
            old = o.db.execute("SELECT digest FROM signals WHERE id=?", (sid,)).fetchone()
            if old and old[0] != digest:
                raise ValueError("Signal occurrence reused with changed payload")
            o.db.execute(
                "INSERT OR IGNORE INTO signals VALUES (?,?,?,?,?,?,?,NULL,?)",
                (sid, source, principal.id, occurrence, digest, kind, encode(payload), time.time()),
            )
            o.event(
                "signal_published",
                sid=sid,
                domain=self.domain,
                principal=principal.id,
                source=source,
                kind=kind,
            )
        return self.dispatch(sid)

    def dispatch(self, sid):
        o = self.orchestrator
        s = o.db.execute("SELECT * FROM signals WHERE id=?", (sid,)).fetchone()
        if not s:
            raise ValueError("Unknown signal")
        if s["task_id"] is not None:
            return s["task_id"]
        # Recoverable two-transaction handoff: submission idempotency survives a crash.
        t = o.submit(s["kind"], json.loads(s["payload"]), "signal:" + sid, occurrence=sid)
        with o.tx():
            o.db.execute("UPDATE signals SET task_id=? WHERE id=?", (t, sid))
        return t

    def recover(self):
        for row in self.orchestrator.db.execute("SELECT id FROM signals WHERE task_id IS NULL").fetchall():
            self.dispatch(row[0])
