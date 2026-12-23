"""Host-authorized, bounded LangGraph execution over the offline task journal.

The approved graph and the independently supplied, expiring execution permits
are trusted host inputs, not A2A payloads or agent suggestions. LangGraph owns
scheduling; a completed Journal transaction is the only dependency evidence.
There is no durable DAG lock or distributed side-effect guarantee here.
"""
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
import json
from typing import Annotated, TypedDict

from langgraph.graph import START, END, StateGraph
from langsmith import tracing_context

from .a2a import VERSION, canonical, request, response
from .policy import Blocked, LocalGrant, digest, enforce, identifier
from .transaction import Journal, TaskBinding


def _hash(raw):
    return sha256(raw).hexdigest()


@dataclass(frozen=True)
class NodeSpec:
    node_id: str
    task: str
    principal: str
    parent: str | None = None
    requires: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunPlan:
    tenant: str
    run_id: str
    nodes: tuple[NodeSpec, ...]

    @property
    def pin(self):
        _topology(self)
        # Preserve the reviewed manifest's order; reordering requires a new permit.
        return _hash(canonical({"contract": "agents365-offline-dag@1", **asdict(self)}))


@dataclass(frozen=True)
class GraphPermit:
    """Trusted host grant; never construct this from a planning receipt."""
    tenant: str
    run_id: str
    plan_sha256: str
    expires_at: datetime


@dataclass(frozen=True)
class NodeBinding:
    binding: TaskBinding
    source: object
    adapter: object
    business: object | None = None
    memory: object | None = None


@dataclass(frozen=True)
class NodeReceipt:
    node: str
    task: str
    message: str
    reply_sha256: str
    predecessors: tuple[tuple[str, str], ...]
    reply: bytes


def _topology(plan):
    if type(plan) is not RunPlan or type(plan.nodes) is not tuple or not 1 <= len(plan.nodes) <= 32:
        raise Blocked("invalid_graph_manifest")
    identifier(plan.tenant)
    identifier(plan.run_id)
    parents, deps, tasks = {}, {}, set()
    for n in plan.nodes:
        if type(n) is not NodeSpec or type(n.requires) is not tuple or len(n.requires) >= len(plan.nodes):
            raise Blocked("invalid_graph_node")
        for val in (n.node_id, n.task, n.principal, *n.requires):
            identifier(val)
        if n.parent is not None:
            identifier(n.parent)
        if (n.node_id in deps or n.task in tasks or len(set(n.requires)) != len(n.requires)
                or (n.parent is None and n.requires)):
            raise Blocked("ambiguous_graph_node")
        parents[n.node_id] = n.parent
        deps[n.node_id] = tuple(sorted(set(n.requires) | ({n.parent} if n.parent else set())))
        tasks.add(n.task)
    if sum(p is None for p in parents.values()) != 1 or any(set(d) - deps.keys() for d in deps.values()):
        raise Blocked("invalid_graph_dependencies")
    done = set()
    while len(done) != len(deps):
        ready = {k for k, d in deps.items() if k not in done and done.issuperset(d)}
        if not ready:
            raise Blocked("cyclic_graph_dependencies")
        done.update(ready)
    return deps


def message_id(plan, node_id, predecessors=()):
    """Predeclare a node's request identity; this grants no execution authority."""
    deps = _topology(plan)
    if node_id not in deps or type(predecessors) is not tuple:
        raise Blocked("invalid_graph_lineage")
    if any(type(p) is not tuple or len(p) != 2 for p in predecessors):
        raise Blocked("invalid_graph_lineage")
    if tuple(p[0] for p in predecessors) != deps[node_id]:
        raise Blocked("invalid_graph_lineage")
    for _, pin in predecessors:
        digest(pin)
    return _hash(canonical([plan.pin, node_id, predecessors]))


def _merge(left, right):
    if left.keys() & right.keys():
        raise Blocked("duplicate_graph_completion")
    return {**left, **right}


class _State(TypedDict):
    receipts: Annotated[dict[str, NodeReceipt], _merge]


def run_graph(plan, *, tenant, run_id, permit, bindings, journal, clock, max_concurrency=1):
    """Execute from an empty state; callers cannot seed or resume using their own receipts."""
    deps = _topology(plan)
    pin = plan.pin
    def allowed():
        if (type(permit) is not GraphPermit or (tenant, run_id, pin) != (
                permit.tenant, permit.run_id, permit.plan_sha256)
                or (tenant, run_id) != (plan.tenant, plan.run_id)):
            raise Blocked("graph_execution_not_authorized")
        now = clock()
        if (type(permit.expires_at) is not datetime or type(now) is not datetime
                or permit.expires_at.utcoffset() is None or now.utcoffset() is None
                or not 0 < (permit.expires_at - now).total_seconds() <= 900):
            raise Blocked("invalid_graph_lease")
        return now

    allowed()
    if (type(bindings) is not dict or bindings.keys() != deps.keys() or not isinstance(journal, Journal)
            or type(max_concurrency) is not int or not 1 <= max_concurrency <= 32):
        raise Blocked("invalid_graph_host_bindings")
    bindings = bindings.copy()

    def authorize_node(n):
        host = bindings[n.node_id]
        if (type(host) is not NodeBinding or not isinstance(host.binding, TaskBinding)
                or not isinstance(host.binding.lease, LocalGrant)):
            raise Blocked("invalid_graph_node_binding")
        lease = host.binding.lease
        enforce(lease, n.principal, tenant, n.task, lease.skill, lease.knowledge_sha256, allowed())
        digest(host.binding.planning_sha256)
        identifier(host.adapter.adapter_id)
        return host, lease

    for n in plan.nodes:
        authorize_node(n)
    journal.pin_graph(tenant=tenant, run_id=run_id, plan_pin=pin, authorize=allowed)
    graph = StateGraph(_State)

    def node(n):
        def dispatch(state):
            host, lease = authorize_node(n)
            previous = state["receipts"]
            if n.node_id in previous or any(d not in previous for d in deps[n.node_id]):
                raise Blocked("graph_interlock_unsatisfied")
            lineage = tuple((d, previous[d].reply_sha256) for d in deps[n.node_id])
            message = message_id(plan, n.node_id, lineage)
            wire = request(message, n.task, lease.skill, lease.knowledge_sha256)
            kwargs = {k: v for k, v in (("business", host.business), ("memory", host.memory))
                      if v is not None}
            # Checking graph authority inside Journal's clock also fences commit/replay
            # if the graph lease expires while the task or adapter is being evaluated.
            raw = journal.dispatch(wire, version=VERSION, principal=n.principal, tenant=tenant,
                                   binding=host.binding, source=host.source, adapter=host.adapter,
                                   clock=allowed, **kwargs)
            try:
                record = json.loads(raw)["message"]["parts"][0]["data"]
                expected = {"tenant": tenant, "task": n.task, "principal": n.principal,
                            "adapter": host.adapter.adapter_id, "skill": lease.skill,
                            "knowledgeSha256": lease.knowledge_sha256, "messageId": message,
                            "planningSha256": host.binding.planning_sha256, "skillVersion": host.binding.skill_version,
                            "requestSha256": _hash(wire), "outputSha256": _hash(canonical(record["output"])),
                            "authority": "none"}
                if any(record.get(k) != v for k, v in expected.items()) or raw != response(message, record):
                    raise Blocked("unverified_graph_receipt")
            except (KeyError, IndexError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
                raise Blocked("unverified_graph_receipt") from exc
            allowed()
            result = NodeReceipt(n.node_id, n.task, message, _hash(raw), lineage, raw)
            return {"receipts": {n.node_id: result}}
        return dispatch

    for n in plan.nodes:
        graph.add_node(n.node_id, node(n))
    consumed = {dep for input_nodes in deps.values() for dep in input_nodes}
    for key, predecessors in deps.items():
        if predecessors:
            graph.add_edge(list(predecessors), key)
        else:
            graph.add_edge(START, key)
        if key not in consumed:
            graph.add_edge(key, END)
    with tracing_context(enabled=False, parent=False):
        final = graph.compile().invoke({"receipts": {}}, config={
            "recursion_limit": len(plan.nodes) + 2, "max_concurrency": max_concurrency})
    if final["receipts"].keys() != deps.keys():
        raise Blocked("graph_incomplete")
    allowed()
    return {key: final["receipts"][key] for key in sorted(deps)}
