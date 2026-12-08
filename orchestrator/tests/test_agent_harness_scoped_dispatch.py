from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from agent_harness.a2a import canonical, request
from agent_harness.context import ContextGrant, Edge, Fact, Ontology, Period, Ref
from agent_harness.okf import concept
from agent_harness.policy import Blocked, LocalGrant
from agent_harness.runtime import MetadataInspector
from agent_harness.transaction import CONTEXT_SKILL_VERSION, ContextBinding, Journal, TaskBinding


class ScopedDispatchTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "journal.sqlite"
        self.now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.end = self.now + timedelta(minutes=2)
        period = Period(self.now, self.end, self.now, self.end)
        root, child = Ref("build", "example"), Ref("report", "reviewed")
        rules = Ontology("release-v1", "inspect-build", "build",
                         (("build", "result", "report"),), ("episodic", "semantic", "global"))
        grant = ContextGrant("reviewer", "tenant-a", "task", rules.pin, root,
                             frozenset((root, child)), frozenset(rules.layers), self.end)
        self.context = ContextBinding(grant, rules, self.now, self.now)
        knowledge = concept("Reference", "Fixture", "Synthetic.")
        pin = sha256(knowledge).hexdigest()
        self.binding = TaskBinding(LocalGrant("reviewer", "tenant-a", "task", "inspect-knowledge", pin,
                                            self.end + timedelta(seconds=30)),
                                   CONTEXT_SKILL_VERSION, "1" * 64, self.context)
        self.wire = request("event", "task", "inspect-knowledge", pin)
        self.business, self.memory, self.source = Mock(), Mock(), Mock()
        self.source.read.return_value = knowledge
        self.business.facts.side_effect = lambda tenant, subject: (
            Fact(tenant, subject, "test-data", "v1", "Synthetic private fact", period),
        ) if subject == root else ()
        self.business.outgoing.return_value = (
            Edge("tenant-a", root, "result", child, "test-graph", "v2", period),
        )
        self.memory.recall.side_effect = lambda layer, tenant, subjects, intent: (
            Fact(None, None, "handbook", "v3", "Public reference", period, True),
        ) if layer == "global" else ()
        self.adapter = Mock(wraps=MetadataInspector())
        self.adapter.adapter_id = "offline-observer"

    def dispatch(self, **changes):
        return Journal(self.path).dispatch(self.wire, **({
            "version": "1.0", "principal": "reviewer", "tenant": "tenant-a", "binding": self.binding,
            "business": self.business, "memory": self.memory, "source": self.source,
            "adapter": self.adapter, "clock": lambda: self.now,
        } | changes))

    def test_scoped_context_reaches_adapter_and_exact_receipt_survives_concurrent_reopen(self):
        Journal(self.path)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = tuple(pool.map(lambda _: self.dispatch(), range(2)))
        self.assertEqual(first, second)
        self.assertEqual(first, self.dispatch(business=None, memory=None))
        self.adapter.inspect_context.assert_called_once()
        self.adapter.inspect.assert_not_called()
        self.source.read.assert_called_once()
        self.assertEqual(self.business.facts.call_count, 2)
        self.assertEqual(self.memory.recall.call_count, 3)
        context_bytes = self.adapter.inspect_context.call_args.args[-1]
        context = json.loads(context_bytes)
        self.assertEqual(canonical(context), context_bytes)
        self.assertEqual(context["memory"]["global"][0]["data"], "Public reference")
        self.assertEqual(context["business_facts"][0]["data"], "Synthetic private fact")
        receipt = json.loads(first)["message"]["parts"][0]["data"]
        proof = receipt["contextEvidence"]
        self.assertEqual(proof["contextSha256"], sha256(context_bytes).hexdigest())
        self.assertEqual(receipt["output"]["contextSha256"], proof["contextSha256"])
        self.assertEqual(proof["ontologySha256"], self.context.ontology.pin)
        self.assertEqual((proof["effectiveAt"], proof["asKnownAt"]), (self.now.isoformat(),) * 2)
        self.assertEqual(proof["sources"], [["business", "test-data", "v1"], ["global", "handbook", "v3"],
                                            ["graph", "test-graph", "v2"]])
        self.assertEqual(proof["missing"], {"business_facts_for": [["report", "reviewed"]],
                                           "memory_layers": ["episodic", "semantic"]})
        self.assertNotIn(b"Synthetic private fact", first)
        self.assertEqual(receipt["authority"], "none")

    def test_absent_or_mismatched_scope_denied_before_ports(self):
        for context in (None, replace(self.context, grant=None),
                        replace(self.context, ontology=replace(self.context.ontology, version="changed")),
                        replace(self.context, grant=replace(self.context.grant, tenant="tenant-b"))):
            with self.subTest(context=context), self.assertRaises(Blocked):
                self.dispatch(binding=replace(self.binding, context=context))
        for missing in ({"memory": None}, {"business": None}):
            with self.assertRaisesRegex(Blocked, "missing_context_ports"):
                self.dispatch(**missing)
        self.assertFalse(self.business.mock_calls or self.memory.mock_calls or self.source.mock_calls)

    def test_changed_asof_scope_or_expired_context_cannot_read_or_reuse_receipt(self):
        self.dispatch()
        self.source.reset_mock()
        self.business.reset_mock()
        self.memory.reset_mock()
        self.adapter.reset_mock()
        for context in (replace(self.context, as_known_at=self.now - timedelta(days=1)),
                        replace(self.context, grant=replace(self.context.grant, entities=frozenset(
                            [self.context.grant.root])))):
            with self.assertRaisesRegex(Blocked, "idempotency_conflict"):
                self.dispatch(binding=replace(self.binding, context=context))
        with self.assertRaisesRegex(Blocked, "context_time_denied"):
            self.dispatch(clock=lambda: self.end)
        self.assertFalse(self.business.mock_calls or self.memory.mock_calls or self.source.mock_calls
                         or self.adapter.mock_calls)

    def test_scope_expiring_during_graph_read_stops_next_port_then_retry_succeeds(self):
        time = [self.now]
        facts = self.business.facts.side_effect
        def expire(**kwargs):
            time[0] = self.end
            return facts(**kwargs)
        self.business.facts.side_effect = expire
        with self.assertRaisesRegex(Blocked, "context_time_denied"):
            self.dispatch(clock=lambda: time[0])
        self.business.outgoing.assert_not_called()
        self.memory.recall.assert_not_called()
        self.source.read.assert_not_called()
        self.adapter.inspect_context.assert_not_called()
        self.business.facts.side_effect = facts
        self.assertTrue(self.dispatch())

    def test_wrong_adapter_evidence_rolls_back_without_persisting_success(self):
        self.adapter.inspect_context.return_value = {"contextSha256": "0" * 64}
        with self.assertRaisesRegex(Blocked, "adapter_context_digest_mismatch"):
            self.dispatch()
        self.assertTrue(self.dispatch(adapter=MetadataInspector()))
        self.assertEqual(self.source.read.call_count, 2)
