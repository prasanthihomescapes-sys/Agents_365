from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from agent_harness.interlocks import GraphPermit, NodeBinding, NodeSpec, RunPlan, message_id, run_graph
from agent_harness.okf import concept
from agent_harness.policy import Blocked, LocalGrant
from agent_harness.runtime import MetadataInspector
from agent_harness.transaction import SKILL_VERSION, Journal, TaskBinding


class InterlockTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "tasks.sqlite"
        self.journal = Journal(self.path)
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.expiry = self.now + timedelta(seconds=60)
        self.plan = RunPlan("tenant", "run", (
            NodeSpec("intake", "spec", "architect"), NodeSpec("build", "code", "builder", "intake"),
            NodeSpec("checks", "lint", "qa", "intake"), NodeSpec("gate", "report", "qa", "build", ("checks",)),
        ))
        self.permit = GraphPermit("tenant", "run", self.plan.pin, self.expiry)
        self.bindings = {}
        self.seen = []
        for n in self.plan.nodes:
            knowledge = concept("Reference", n.task, "Example")
            lease = LocalGrant(n.principal, "tenant", n.task, "inspect-knowledge",
                               sha256(knowledge).hexdigest(), self.expiry)
            def read(*, tenant, task, sha256, expected=lease, raw=knowledge):
                if (tenant, task, sha256) != (expected.tenant, expected.task, expected.knowledge_sha256):
                    raise AssertionError("misrouted source")
                self.seen.append(task)
                return raw
            self.bindings[n.node_id] = NodeBinding(TaskBinding(lease, SKILL_VERSION, "6"*64),
                                                   Mock(read=read), MetadataInspector())

    def execute(self, plan=None, **kwargs):
        return run_graph(plan or self.plan, **({"tenant": "tenant", "run_id": "run", "permit": self.permit,
                          "bindings": self.bindings, "journal": self.journal,
                          "clock": lambda: self.now, "max_concurrency": 2} | kwargs))

    def test_fan_out_fan_in_and_exact_idempotent_rerun(self):
        first = self.execute()
        self.assertEqual(set(first), {"intake", "build", "checks", "gate"})
        self.assertEqual((self.seen[0], self.seen[-1]), ("spec", "report"))
        for key in ("build", "checks"):
            self.assertEqual(first[key].predecessors, (("intake", first["intake"].reply_sha256),))
        self.assertEqual(first["gate"].predecessors, tuple((k, first[k].reply_sha256) for k in ("build","checks")))
        for key, node in first.items():
            self.assertEqual(sha256(node.reply).hexdigest(), node.reply_sha256)
            self.assertEqual(node.message, message_id(self.plan, key, node.predecessors))
        self.assertEqual(first, self.execute(journal=Journal(self.path)))
        self.assertEqual(len(self.seen), 4)

    def test_plan_or_cross_tenant_permit_cannot_execute(self):
        changes = ({'permit': None}, {'permit': self.plan}, {'run_id': 'other'}, {'tenant': 'elsewhere'},
                   {'permit': replace(self.permit, expires_at=self.now)}, {'bindings': {}},
                   {'max_concurrency': True})
        for change in changes:
            with self.subTest(change=change), self.assertRaises(Blocked):
                self.execute(**change)
        widened = replace(self.plan, nodes=self.plan.nodes[:-1] + (replace(self.plan.nodes[-1], requires=()),))
        with self.assertRaisesRegex(Blocked, "not_authorized"):
            self.execute(widened)
        with self.assertRaisesRegex(Blocked, "scope_mismatch"):
            self.execute(bindings=self.bindings | {"gate": self.bindings["checks"]})
        self.assertFalse(self.seen)

    def test_unverified_predecessor_prevents_child_and_allows_exact_restart(self):
        class FailingInspector(MetadataInspector):
            def inspect(self, *args):
                raise Blocked("offline_adapter_failure")
        with self.assertRaisesRegex(Blocked, "offline_adapter_failure"):
            self.execute(bindings=self.bindings | {"build": replace(self.bindings["build"], adapter=FailingInspector())})
        self.assertNotIn("report", self.seen)
        self.assertEqual(self.seen.count("spec"), 1)
        self.execute(journal=Journal(self.path))
        self.assertEqual(self.seen.count("spec"), 1)
        self.assertEqual(self.seen.count("report"), 1)

    def test_wrong_or_missing_predecessor_receipt_is_rejected(self):
        first = self.execute()
        orig = self.journal.dispatch
        def stale(wire, **kwargs):
            if kwargs["binding"] is self.bindings["build"].binding:
                return first["checks"].reply
            return orig(wire, **kwargs)
        with patch.object(self.journal, "dispatch", stale), self.assertRaisesRegex(Blocked, "unverified_graph_receipt"):
            self.execute()
        with self.assertRaisesRegex(Blocked, "invalid_graph_lineage"):
            message_id(self.plan, "gate", (("build", first["build"].reply_sha256),))
        with self.assertRaisesRegex(Blocked, "invalid_digest"):
            message_id(self.plan, "build", (("intake", "not evidence"),))

    def test_expiry_rolls_back_before_downstream_execution(self):
        now = [self.now]
        class ExpiringInspector(MetadataInspector):
            def inspect(inner, *args):
                now[0] = self.expiry
                return super().inspect(*args)
        with self.assertRaisesRegex(Blocked, "invalid_graph_lease"):
            self.execute(bindings=self.bindings | {"intake": replace(self.bindings["intake"], adapter=ExpiringInspector())},
                         clock=lambda: now[0])
        self.assertEqual(self.seen, ["spec"])
        self.execute()
        self.assertEqual(self.seen.count("spec"), 2)

    def test_reapproval_cannot_change_a_pinned_run_after_reopen(self):
        self.execute()
        changed = replace(self.plan, nodes=self.plan.nodes[:-1] + (replace(self.plan.nodes[-1], requires=()),))
        reapproved = replace(self.permit, plan_sha256=changed.pin)
        with self.assertRaisesRegex(Blocked, "graph_run_manifest_conflict"):
            self.execute(changed, permit=reapproved, journal=Journal(self.path))
        self.assertEqual(len(self.seen), 4)
        self.execute(journal=Journal(self.path))
        self.assertEqual(len(self.seen), 4)

    def test_unreachable_cyclic_and_ambiguous_nodes_are_rejected(self):
        root, b, c, d = self.plan.nodes
        for invalid in ((root,b,c,replace(d,requires=("unknown",))), (root,replace(b,parent="checks"),replace(c,parent="build")),
                        (root,b,replace(c,parent=None)), (root,b,replace(c,task=b.task))):
            with self.subTest(invalid=invalid), self.assertRaises(Blocked):
                self.execute(replace(self.plan, nodes=invalid))
        self.assertFalse(self.seen)


if __name__ == "__main__":
    unittest.main()
