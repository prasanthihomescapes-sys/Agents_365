from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import Mock

from agent_harness.context import ContextGrant, Edge, Fact, Ontology, Period, Ref, resolve
from agent_harness.policy import Blocked

D = datetime(2026, 12, 6, tzinfo=timezone.utc)
WINDOW = Period(D - timedelta(days=8), D + timedelta(days=1), D - timedelta(days=8), D + timedelta(days=1))


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.root, self.connected, self.denied = Ref("order", "sample"), Ref("review", "returned"), Ref("review", "hidden")
        self.rules = Ontology("order-operations-v1", "understand-return", "order",
                              (("order", "reviewed-by", "review"),), ("episodic", "semantic", "global"))
        self.scope = ContextGrant("worker", "tenant-a", "task-1", self.rules.pin, self.root,
                                  frozenset({self.root, self.connected}), frozenset(self.rules.layers),
                                  D + timedelta(seconds=60))
        self.business = Mock()
        self.memory = Mock()
        self.business.facts.side_effect = lambda tenant, subject: (
            Fact(tenant, subject, "business-export", "v1", f"Record for {subject.key}", WINDOW),
        )
        self.business.outgoing.return_value = (
            Edge("tenant-a", self.root, "reviewed-by", self.connected, "graph", "v1", WINDOW),
            Edge("tenant-a", self.root, "reviewed-by", self.denied, "graph", "v1", WINDOW),
        )
        self.memory.recall.side_effect = lambda layer, tenant, subjects, intent: (
            Fact(None, None, "public-reference", "v1", "General guidance.", WINDOW, True),
        ) if layer == "global" else (
            Fact(tenant, self.root, f"{layer}-store", "v1", f"{layer} memory.", WINDOW),
        )

    def run_task(self, **changes):
        return resolve(**({"principal": "worker", "tenant": "tenant-a", "task": "task-1", "root": self.root,
                            "ontology": self.rules, "grant": self.scope, "effective_at": D, "as_known_at": D,
                            "now": D, "business": self.business, "memory": self.memory} | changes))

    def test_generic_relationships_assemble_separate_planes(self):
        result = self.run_task()
        context = result["context"]
        self.assertEqual(result, self.run_task())
        self.assertEqual(set(context["memory"]), {"episodic", "semantic", "global"})
        self.assertEqual(len(context["relationships"]), 1)
        self.assertEqual(len(context["business_facts"]), 2)
        self.assertNotIn("hidden", str(context))
        self.assertEqual(context["authority"], "none")
        self.assertEqual(len(result["context_sha256"]), 64)

    def test_business_time_and_knowledge_time_filter_independently(self):
        cutoff = D - timedelta(days=1)
        edge = Edge("tenant-a", self.root, "reviewed-by", self.connected, "graph", "v1",
                    replace(WINDOW, known_from=cutoff))
        self.business.outgoing.return_value = (edge,)
        self.assertEqual(len(self.run_task()["context"]["relationships"]), 1)
        self.assertFalse(self.run_task(as_known_at=cutoff - timedelta(seconds=1))["context"]["relationships"])
        self.business.outgoing.return_value = (replace(edge, period=replace(WINDOW, valid_to=cutoff)),)
        self.assertFalse(self.run_task()["context"]["relationships"])
        self.assertEqual(len(self.run_task(effective_at=cutoff - timedelta(seconds=1))["context"]["relationships"]), 1)

    def test_wrong_task_and_ontology_stop_before_any_read(self):
        for changes in ({"task": "task-2"}, {"principal": "unknown"}, {"tenant": "tenant-b"},
                        {"ontology": replace(self.rules, version="order-operations-v2")}, {"now": self.scope.expires_at}):
            with self.subTest(changes=changes), self.assertRaises(Blocked):
                self.run_task(**changes)
        self.business.facts.assert_not_called()
        self.memory.recall.assert_not_called()

    def test_global_memory_rejects_tenant_content_and_missing_is_explicit(self):
        self.memory.recall.side_effect = None
        self.memory.recall.return_value = (Fact("tenant-a", self.root, "tenant-only", "v1", "Private.", WINDOW),)
        with self.assertRaisesRegex(Blocked, "memory_source_scope_mismatch"):
            self.run_task()
        self.memory.recall.return_value = ()
        self.business.facts.side_effect = None
        self.business.facts.return_value = ()
        missing = self.run_task()["context"]["missing"]
        self.assertEqual(len(missing["business_facts_for"]), 2)
        self.assertEqual(missing["memory_layers"], ["episodic", "global", "semantic"])
