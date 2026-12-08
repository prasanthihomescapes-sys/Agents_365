"""Exercise a synthetic three-node harness workflow without credentials or spend."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from core import fingerprint
from studio_model_evaluation import VERSION as EVAL_VERSION

from .a2a import canonical, request
from .evaluation import grade_receipts
from .demo import _reviewed_plan
from .fixtures import demo_context
from .interlocks import GraphPermit, NodeBinding, NodeSpec, RunPlan, message_id, run_graph
from .okf import concept
from .policy import Blocked, LocalGrant
from .runtime import MetadataInspector
from .transaction import CONTEXT_SKILL_VERSION, SKILL_VERSION, ContextBinding, Journal, TaskBinding


def fixture_run(source_commit):
    packet, snapshot, handoff = _reviewed_plan()
    planning = handoff["evidence"]["review_packet_sha256"]
    now = datetime.now(timezone.utc)
    tenant, run_id, skill = "demo-tenant", packet["job_id"], "inspect-knowledge"
    knowledge = concept("Reference", "Review evidence", "# Synthetic reference\nNo external records.\n")
    pin = sha256(knowledge).hexdigest()
    nodes = (NodeSpec("reference", "reference-task", "reference-agent"),
             NodeSpec("record", "record-task", "record-agent", parent="reference"),
             NodeSpec("review", "review-task", "review-agent", parent="reference", requires=("record",)))
    plan = RunPlan(tenant, run_id, nodes)
    expiry = now + timedelta(minutes=5)
    ontology, grant, graph, memory = demo_context(
        principal=nodes[2].principal, tenant=tenant, task=nodes[2].task, now=now)
    context = ContextBinding(grant, ontology, now, now)

    class Source:
        reads = 0

        def read(self, *, tenant, task, sha256):
            if tenant != plan.tenant or task not in {node.task for node in nodes} or sha256 != pin:
                raise Blocked("fixture_scope_mismatch")
            self.reads += 1
            return knowledge

    class Inspector(MetadataInspector):
        calls = 0

        def inspect(self, kind, title, markdown):
            self.calls += 1
            return super().inspect(kind, title, markdown)

    source = Source()
    inspectors = {}
    bindings = {}
    for node in nodes:
        scoped = node.node_id == "review"
        lease = LocalGrant(node.principal, tenant, node.task, skill, pin, expiry)
        binding = TaskBinding(lease, CONTEXT_SKILL_VERSION if scoped else SKILL_VERSION,
                              planning, context=context if scoped else None)
        inspectors[node.node_id] = Inspector()
        bindings[node.node_id] = NodeBinding(binding, source, inspectors[node.node_id],
                                            business=graph if scoped else None,
                                            memory=memory if scoped else None)
    permit = GraphPermit(tenant, run_id, plan.pin, expiry)

    # Only the root has an A2A ID known before execution; downstream IDs
    # incorporate actual dependency receipts, not caller-supplied placeholders.
    root = nodes[0]
    case = root.node_id
    mid = message_id(plan, case)
    expected_output = {"kind": "Reference", "title": "Review evidence", "lineCount": 2}
    output_pin = sha256(canonical(expected_output)).hexdigest()
    suite = {"version": EVAL_VERSION, "id": "offline-harness-demo",
             "rubric_sha256": fingerprint(["Exact typed metadata", expected_output]),
             "cases": [{"id": case, "expected": True}]}
    suite_pin = fingerprint(suite)
    cohort = {"provider": "local-fixture", "model": inspectors[case].adapter_id,
              "origin": "fixture", "dispatch": "fixture"}
    evaluation_plan = {"version": "harness-receipt-evaluation@1", "suiteSha256": suite_pin, "cohort": cohort,
                       "cases": [{"id": case, "tenant": tenant, "principal": root.principal, "task": root.task,
                                  "messageId": mid, "adapter": inspectors[case].adapter_id,
                                  "skill": skill, "skillVersion": SKILL_VERSION, "planningSha256": planning,
                                  "knowledgeSha256": pin, "positiveOutputSha256": output_pin,
                                  "requestSha256": sha256(request(mid, root.task, skill, pin)).hexdigest()}]}
    evaluation_plan_pin = fingerprint(evaluation_plan)

    def reads():
        return source.reads, graph.reads, memory.reads

    with TemporaryDirectory(prefix="agents365-workflow-") as directory:
        path = Path(directory) / "receipts.db"
        arguments = dict(tenant=tenant, run_id=run_id, bindings=bindings, permit=permit,
                         clock=lambda: datetime.now(timezone.utc))
        first = run_graph(plan, journal=Journal(path), **arguments)
        initial_reads = reads()
        replay = run_graph(plan, journal=Journal(path), **arguments)
        if first != replay or reads() != initial_reads or min(initial_reads) < 1:
            raise Blocked("workflow_replay_unverified")
    if any(inspector.calls != 1 for inspector in inspectors.values()):
        raise Blocked("workflow_adapter_replay_unverified")

    def data(node):
        return json.loads(first[node].reply)["message"]["parts"][0]["data"]

    run = {"version": EVAL_VERSION, "suite_sha256": suite_pin, "source_commit": source_commit,
           **cohort,
           "api_cost_usd_micros": None, "cost_evidence_sha256": None,
           "observations": [{"id": case, "predicted": data(case)["outputSha256"] == output_pin,
                             "attempts": inspectors[case].calls, "evidence_sha256": first[case].reply_sha256}]}
    score = grade_receipts(suite, suite_pin, evaluation_plan, evaluation_plan_pin, run,
                           fingerprint(run), {case: first[case].reply})
    return {"verified_planning_roles": len(snapshot["verified_roles"]), "live_provider": False,
            "identical_replay_after_reopen": True, "source_reads": initial_reads,
            "plan_sha256": plan.pin, "evaluation": score,
            "nodes": {node: {"task": receipt.task, "reply_sha256": receipt.reply_sha256,
                             "predecessors": dict(receipt.predecessors), "receipt": data(node)}
                      for node, receipt in sorted(first.items())}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-commit", required=True, help="Provenance label for the checkout being tested")
    print(json.dumps(fixture_run(parser.parse_args().source_commit), indent=2, sort_keys=True))
