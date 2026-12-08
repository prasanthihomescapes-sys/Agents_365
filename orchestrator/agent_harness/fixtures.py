"""Synthetic graph/memory read ports for the offline execution demo only."""
from datetime import timedelta

from .context import ContextGrant, Edge, Fact, Ontology, Period, Ref
from .policy import Blocked


def demo_context(*, principal, tenant, task, now):
    # A compliance review is a fixture, not a hardcoded resolver intent.
    root, record = Ref("review", "review-01"), Ref("record", "record-01")
    ontology = Ontology("v1", "review-evidence", "review",
                        (("review", "uses", "record"),), ("episodic", "semantic", "global"))
    grant = ContextGrant(principal, tenant, task, ontology.pin, root, frozenset((root, record)),
                         frozenset(ontology.layers), now + timedelta(minutes=5))
    period = Period(now - timedelta(days=3), now + timedelta(days=1),
                    now - timedelta(days=2), now + timedelta(days=1))

    class Graph:
        reads = 0

        def facts(self, *, tenant, subject):
            if tenant != grant.tenant or subject not in grant.entities:
                raise Blocked("fixture_scope_mismatch")
            self.reads += 1
            return (Fact(tenant, subject, "review-ledger", "v2", "Synthetic evidence only.", period),)

        def outgoing(self, *, tenant, subject, relations):
            if (tenant, subject, relations) != (grant.tenant, root, frozenset({"uses"})):
                raise Blocked("fixture_scope_mismatch")
            self.reads += 1
            return (Edge(tenant, root, "uses", record, "review-graph", "v1", period),)

    class Memory:
        reads = 0

        def recall(self, *, layer, tenant, subjects, intent):
            self.reads += 1
            if intent != ontology.intent:
                raise Blocked("fixture_scope_mismatch")
            if layer == "global":
                if tenant is not None or subjects:
                    raise Blocked("fixture_scope_mismatch")
                return (Fact(None, None, "public-handbook", "v1", "Synthetic reference.", period, True),)
            if tenant != grant.tenant or subjects != grant.entities:
                raise Blocked("fixture_scope_mismatch")
            if layer == "episodic":
                return (Fact(tenant, root, "review-history", "v3", "Synthetic event.", period),)
            if layer == "semantic":
                return ()  # Missing is demonstrably distinct from authorization.
            raise Blocked("fixture_scope_mismatch")

    return ontology, grant, Graph(), Memory()
