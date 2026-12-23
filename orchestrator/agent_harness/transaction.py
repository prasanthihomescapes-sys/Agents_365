"""Task-local context loader and atomic idempotent journal for the offline harness."""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Protocol

from .a2a import VERSION, canonical, decode, response
from .context import ContextGrant, Ontology, authorize_context, resolve
from .policy import Blocked, LocalGrant, digest, enforce, identifier
from .runtime import KnowledgeInspector, _handle

SKILL_VERSION = "inspect-knowledge@1"
CONTEXT_SKILL_VERSION = "inspect-knowledge@2"


@dataclass(frozen=True)
class ContextBinding:
    grant: ContextGrant
    ontology: Ontology
    effective_at: datetime
    as_known_at: datetime

    def arguments(self, principal, tenant, task):
        if type(self.grant) is not ContextGrant:
            raise Blocked("missing_context_grant")
        return dict(principal=principal, tenant=tenant, task=task, root=self.grant.root,
                    ontology=self.ontology, grant=self.grant,
                    effective_at=self.effective_at, as_known_at=self.as_known_at)

    def replay_scope(self):
        return [self.ontology.pin, self.grant.root.checked(),
                sorted(r.checked() for r in self.grant.entities), sorted(self.grant.layers),
                self.effective_at.isoformat(), self.as_known_at.isoformat()]


def _evidence(resolved):
    payload = resolved["context"]
    planes = {"business": payload["business_facts"], "graph": payload["relationships"],
              **payload["memory"]}
    # Retain provenance, not business fact text, in the durable receipt.
    return {"contextSha256": resolved["context_sha256"], "ontologySha256": payload["ontology_sha256"],
            "effectiveAt": payload["effective_at"], "asKnownAt": payload["as_known_at"],
            "sources": sorted({(plane, row["source"], row["version"])
                               for plane, rows in planes.items() for row in rows}),
            "missing": payload["missing"]}


class KnowledgeSource(Protocol):
    def read(self, *, tenant: str, task: str, sha256: str) -> bytes: ...


@dataclass(frozen=True)
class TaskBinding:
    # Supplied by the trusted task host, not decoded from requests or model output.
    lease: LocalGrant
    skill_version: str
    planning_sha256: str
    context: ContextBinding | None = None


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

    def pin_graph(self, *, tenant, run_id, plan_pin, authorize):
        """Reserve a trusted graph manifest durably before any node executes."""
        identifier(tenant)
        identifier(run_id)
        digest(plan_pin)
        authorize()
        with self._open() as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                authorize()
                db.execute("CREATE TABLE IF NOT EXISTS harness_graph_manifest ("
                           "tenant TEXT NOT NULL, run_id TEXT NOT NULL, plan_sha TEXT NOT NULL, "
                           "PRIMARY KEY (tenant, run_id))")
                db.execute("INSERT INTO harness_graph_manifest VALUES (?, ?, ?) "
                           "ON CONFLICT (tenant, run_id) DO NOTHING", (tenant, run_id, plan_pin))
                stored = db.execute("SELECT plan_sha FROM harness_graph_manifest WHERE tenant=? AND run_id=?",
                                    (tenant, run_id)).fetchone()
                if stored != (plan_pin,):
                    raise Blocked("graph_run_manifest_conflict")
                authorize()
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def dispatch(self, wire, *, version, principal, tenant, binding, source: KnowledgeSource,
                 adapter: KnowledgeInspector, clock, business=None, memory=None):
        if version != VERSION:
            raise Blocked("a2a_version_denied")
        message, task, skill, pin = decode(wire)
        if not isinstance(binding, TaskBinding) or binding.skill_version not in (SKILL_VERSION, CONTEXT_SKILL_VERSION):
            raise Blocked("missing_versioned_task_binding")
        planning = digest(binding.planning_sha256)
        lease = binding.lease

        scoped = binding.skill_version == CONTEXT_SKILL_VERSION
        if scoped:
            if type(binding.context) is not ContextBinding:
                raise Blocked("missing_context_binding")
            context_args = binding.context.arguments(principal, tenant, task)
        elif any(port is not None for port in (binding.context, business, memory)):
            raise Blocked("unexpected_context_binding")

        def authorize():
            now = clock()
            enforce(lease, principal, tenant, task, skill, pin, now)
            if scoped:
                authorize_context(**context_args, now=now)
            return now

        authorize()
        adapter_id = identifier(adapter.adapter_id)
        identity = (tenant, task, message)
        identity_fields = [sha256(wire).hexdigest(), principal, binding.skill_version, planning, adapter_id]
        if scoped:
            identity_fields.append(binding.context.replay_scope())
        request_sha = sha256(canonical(identity_fields)).hexdigest()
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
                    context_bytes = None
                    if scoped:
                        if business is None or memory is None:
                            raise Blocked("missing_context_ports")
                        if not callable(getattr(adapter, "inspect_context", None)):
                            raise Blocked("missing_context_adapter")
                        resolved = resolve(**context_args, now=authorize(), business=business,
                                           memory=memory, before_read=authorize)
                        context_bytes = canonical(resolved["context"])
                        authorize()
                    knowledge = source.read(tenant=tenant, task=task, sha256=pin)
                    reply = _handle(wire, version=version, principal=principal, tenant=tenant, grant=lease,
                                   knowledge=knowledge, adapter=adapter, now=authorize() if scoped else clock(),
                                    context=context_bytes)
                    receipt = json.loads(reply)["message"]["parts"][0]["data"]
                    if scoped:
                        receipt["contextEvidence"] = _evidence(resolved)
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
