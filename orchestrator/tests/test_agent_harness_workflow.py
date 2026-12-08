import unittest

from agent_harness.workflow_demo import fixture_run


class IntegratedHarnessTests(unittest.TestCase):
    def test_planning_graph_scoped_context_replay_and_evidence_close_the_loop(self):
        result = fixture_run("f" * 40)  # Synthetic provenance, not a live branch attestation.
        self.assertEqual(result["verified_planning_roles"], 15)
        self.assertTrue(result["identical_replay_after_reopen"])
        self.assertFalse(result["live_provider"])
        nodes = result["nodes"]
        self.assertEqual(set(nodes), {"reference", "record", "review"})
        self.assertEqual(nodes["review"]["predecessors"], {
            "reference": nodes["reference"]["reply_sha256"], "record": nodes["record"]["reply_sha256"]})
        self.assertNotIn("contextEvidence", nodes["reference"]["receipt"])
        self.assertEqual(nodes["review"]["receipt"]["authority"], "none")
        context = nodes["review"]["receipt"]["contextEvidence"]
        self.assertEqual(context["contextSha256"], nodes["review"]["receipt"]["output"]["contextSha256"])
        self.assertEqual(context["missing"], {"business_facts_for": [], "memory_layers": ["semantic"]})
        self.assertTrue({"business", "graph", "episodic", "global"} <= {item[0] for item in context["sources"]})
        self.assertNotIn("Synthetic evidence", str(context))
        score = result["evaluation"]
        self.assertEqual(score["accuracy"]["rate"], 1.0)
        self.assertFalse(score["promotion_authorized"])
        self.assertFalse(score["release_authorized"])
        self.assertEqual(score["verified_receipts"], 1)
        self.assertEqual(score["cost"]["api_status"], "unmeasured")
        self.assertEqual(score["regression"]["status"], "baseline_not_supplied")
