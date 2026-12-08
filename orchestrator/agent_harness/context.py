"""Bounded, ontology-first assembly of task context from separate read ports."""
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Protocol

from .a2a import canonical
from .policy import Blocked, digest, identifier

LAYERS = frozenset({"episodic", "semantic", "global"})
MAX_GRAPH_ROWS = 100


@dataclass(frozen=True, order=True)
class Ref:
    kind: str
    key: str

    def checked(self):
        return identifier(self.kind), identifier(self.key)


@dataclass(frozen=True)
class Period:
    valid_from: datetime
    valid_to: datetime
    known_from: datetime
    known_to: datetime

    def matches(self, effective, as_known):
        dates = (self.valid_from, self.valid_to, self.known_from, self.known_to)
        if any(not aware(value) for value in dates) or not (
                self.valid_from < self.valid_to and self.known_from < self.known_to):
            raise Blocked("invalid_business_period")
        return self.valid_from <= effective < self.valid_to and self.known_from <= as_known < self.known_to


def aware(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


@dataclass(frozen=True)
class Fact:
    tenant: str | None
    subject: Ref | None  # Global entries must not identify a business entity.
    source: str
    version: str
    text: str
    period: Period
    approved_public_reference: bool = False


@dataclass(frozen=True)
class Edge:
    tenant: str
    origin: Ref
    relation: str
    target: Ref
    source: str
    version: str
    period: Period


class BusinessGraph(Protocol):
    def facts(self, *, tenant: str, subject: Ref) -> tuple[Fact, ...]: ...
    def outgoing(self, *, tenant: str, subject: Ref, relations: frozenset[str]) -> tuple[Edge, ...]: ...


class Memory(Protocol):
    def recall(self, *, layer: str, tenant: str | None,
               subjects: frozenset[Ref], intent: str) -> tuple[Fact, ...]: ...


@dataclass(frozen=True)
class Ontology:
    version: str
    intent: str
    root_kind: str
    relations: tuple[tuple[str, str, str], ...]  # From kind, relation, to kind.
    layers: tuple[str, ...]

    @property
    def pin(self):
        return sha256(canonical([self.version, self.intent, self.root_kind,
                                 self.relations, self.layers])).hexdigest()


@dataclass(frozen=True)
class ContextGrant:
    # Created by a trusted host after authenticating principal and assigning task.
    principal: str
    tenant: str
    task: str
    ontology_pin: str
    root: Ref
    entities: frozenset[Ref]
    layers: frozenset[str]
    expires_at: datetime


def _limited(rows):
    if type(rows) is not tuple or len(rows) > MAX_GRAPH_ROWS:
        raise Blocked("source_result_limit")
    return rows


def _version(row):
    return {"source": identifier(row.source), "version": identifier(row.version),
            "valid_from": row.period.valid_from.isoformat(), "valid_to": row.period.valid_to.isoformat(),
            "known_from": row.period.known_from.isoformat(), "known_to": row.period.known_to.isoformat()}


def _fact(row):
    if type(row.text) is not str or not 0 < len(row.text) <= 1000:
        raise Blocked("invalid_fact")
    return {**_version(row), "subject": row.subject.checked() if row.subject else None,
            "data": row.text}


def authorize_context(*, principal, tenant, task, root, ontology, grant, effective_at, as_known_at, now):
    """Check the host's context scope without reading a data or memory port."""
    if type(ontology) is not Ontology or type(root) is not Ref:
        raise Blocked("missing_context_binding")
    for value in (principal, tenant, task, ontology.version, ontology.intent, ontology.root_kind):
        identifier(value)
    root.checked()
    if not isinstance(grant, ContextGrant) or not all(
            aware(dt) for dt in (now, effective_at, as_known_at, grant.expires_at)):
        raise Blocked("missing_context_grant")
    if not 0 < (grant.expires_at - now).total_seconds() <= 900 or as_known_at > now:
        raise Blocked("context_time_denied")
    if ((principal, tenant, task, root, ontology.pin) !=
            (grant.principal, grant.tenant, grant.task, grant.root, digest(grant.ontology_pin))
            or root.kind != ontology.root_kind or root not in grant.entities or len(grant.entities) > 32
            or not set(ontology.layers) <= grant.layers <= LAYERS
            or len(ontology.layers) != len(set(ontology.layers)) or len(ontology.relations) > 32):
        raise Blocked("context_scope_mismatch")

    for subject in grant.entities:
        if type(subject) is not Ref:
            raise Blocked("invalid_context_entity")
        subject.checked()
    for rule in ontology.relations:
        if len(rule) != 3:
            raise Blocked("invalid_ontology_rule")
        for key in rule:
            identifier(key)


def resolve(*, principal, tenant, task, root, ontology, grant, effective_at, as_known_at, now, business, memory, before_read=None):
    authorize_context(principal=principal, tenant=tenant, task=task, root=root, ontology=ontology,
                      grant=grant, effective_at=effective_at, as_known_at=as_known_at, now=now)
    def read_port(reader, **kwargs):
        if before_read is not None:
            before_read()
        return _limited(reader(**kwargs))

    rules = set(ontology.relations)
    queue = deque([(root, 0)])
    visited, facts, edges = set(), [], []
    while queue:
        subject, depth = queue.popleft()
        if subject in visited:
            continue
        visited.add(subject)
        for fact in read_port(business.facts, tenant=tenant, subject=subject):
            if (type(fact) is not Fact or fact.tenant != tenant or fact.subject != subject
                    or fact.approved_public_reference):
                raise Blocked("business_source_scope_mismatch")
            if fact.period.matches(effective_at, as_known_at):
                facts.append(_fact(fact))
        relations = frozenset(r for kind, r, _ in rules if kind == subject.kind)
        if depth >= 3 or not relations:
            continue
        for edge in read_port(business.outgoing, tenant=tenant, subject=subject, relations=relations):
            if (type(edge) is not Edge or edge.tenant != tenant or edge.origin != subject
                    or (subject.kind, edge.relation, edge.target.kind) not in rules):
                raise Blocked("graph_source_scope_mismatch")
            if edge.target not in grant.entities or not edge.period.matches(effective_at, as_known_at):
                continue
            edges.append({**_version(edge), "from": subject.checked(), "relation": edge.relation,
                          "to": edge.target.checked()})
            queue.append((edge.target, depth + 1))
        if len(facts) + len(edges) > MAX_GRAPH_ROWS:
            raise Blocked("context_budget_exceeded")

    recalled = {}
    for layer in ontology.layers:
        shared = layer == "global"
        scope = None if shared else tenant
        subjects = frozenset() if shared else frozenset(visited)
        recalled[layer] = []
        for fact in read_port(memory.recall, layer=layer, tenant=scope, subjects=subjects, intent=ontology.intent):
            if (type(fact) is not Fact or fact.tenant != scope
                    or (shared and (fact.subject is not None or fact.approved_public_reference is not True))
                    or (not shared and (fact.subject not in subjects or fact.approved_public_reference))):
                raise Blocked("memory_source_scope_mismatch")
            if fact.period.matches(effective_at, as_known_at):
                recalled[layer].append(_fact(fact))
    if len(facts) + len(edges) + sum(map(len, recalled.values())) > MAX_GRAPH_ROWS:
        raise Blocked("context_budget_exceeded")

    observed = {tuple(row["subject"]) for row in facts}
    missing = {"business_facts_for": sorted(subject.checked() for subject in visited if subject.checked() not in observed),
               "memory_layers": sorted(layer for layer, rows in recalled.items() if not rows)}
    payload = {"version": "agents365-context@1", "tenant": tenant, "task": task, "root": root.checked(),
               "ontology_sha256": ontology.pin, "effective_at": effective_at.isoformat(),
               "as_known_at": as_known_at.isoformat(), "business_facts": sorted(facts, key=canonical),
               "relationships": sorted(edges, key=canonical),
               "memory": {layer: sorted(rows, key=canonical) for layer, rows in recalled.items()},
               "missing": missing, "authority": "none"}
    body = canonical(payload)
    if len(body) > 32 * 1024:
        raise Blocked("context_budget_exceeded")
    return {"context": payload, "context_sha256": sha256(body).hexdigest()}
