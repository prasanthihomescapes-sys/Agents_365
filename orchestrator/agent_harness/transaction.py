"""Task-local context loader and atomic idempotent journal for the offline harness."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Protocol

from .a2a import VERSION, canonical, decode, response
from .policy import Blocked, LocalGrant, digest, enforce, identifier
from .runtime import KnowledgeInspector, handle

SKILL_VERSION = "inspect-knowledge@1"


class KnowledgeSource(Protocol):
    def read(self, *, tenant: str, task: str, sha256: str) -> bytes: ...


@dataclass(frozen=True)
class TaskBinding:
    # Supplied by the trusted task host, not decoded from requests or model output.
    lease: LocalGrant
    skill_version: str
    planning_sha256: str


class Journal:
    """Use a trusted local path; this is not a multi-tenant network service."""

    def __init__(self, path):
        target = Path(path)
        if not target.parent.is_dir():
            raise Blocked("journal_unavailable")
        self._path = target
        with self._open() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS task_receipt ("
                "tenant TEXT NOT NULL, task TEXT NOT NULL, message TEXT NOT NULL, "
                "request_sha TEXT NOT NULL, response_sha TEXT NOT NULL, response BLOB NOT NULL, "
                "PRIMARY KEY (tenant, task, message))"
            )

    def _open(self):
        from contextlib import closing

        return closing(sqlite3.connect(self._path, timeout=3, isolation_level=None))

    def dispatch(self, wire, *, version, principal, tenant, binding, source: KnowledgeSource,
                 adapter: KnowledgeInspector, clock):
        if version != VERSION:
            raise Blocked("a2a_version_denied")
        message, task, skill, pin = decode(wire)
        if not isinstance(binding, TaskBinding) or binding.skill_version != SKILL_VERSION:
            raise Blocked("missing_versioned_task_binding")
        planning = digest(binding.planning_sha256)
        lease = binding.lease

        def authorize():
            enforce(lease, principal, tenant, task, skill, pin, clock())

        authorize()
        adapter_id = identifier(adapter.adapter_id)
        identity = (tenant, task, message)
        request_sha = sha256(canonical([sha256(wire).hexdigest(), principal, binding.skill_version,
                                        planning, adapter_id])).hexdigest()
        with self._open() as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                authorize()
                row = db.execute("SELECT request_sha,response_sha,response FROM task_receipt "
                                 "WHERE tenant=? AND task=? AND message=?", identity).fetchone()
                if row is not None:
                    old_request, old_digest, old_response = row
                    if old_request != request_sha:
                        raise Blocked("idempotency_conflict")
                    if sha256(old_response).hexdigest() != old_digest:
                        raise Blocked("journal_receipt_integrity")
                    reply = old_response
                else:
                    knowledge = source.read(tenant=tenant, task=task, sha256=pin)
                    reply = handle(wire, version=version, principal=principal, tenant=tenant, grant=lease,
                                   knowledge=knowledge, adapter=adapter, now=clock())
                    receipt = json.loads(reply)["message"]["parts"][0]["data"]
                    receipt["planningSha256"] = planning
                    receipt["skillVersion"] = binding.skill_version
                    reply = response(message, receipt)
                    db.execute("INSERT INTO task_receipt VALUES (?,?,?,?,?,?)",
                               (*identity, request_sha, sha256(reply).hexdigest(), reply))
                authorize()
                db.execute("COMMIT")
                return reply
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
