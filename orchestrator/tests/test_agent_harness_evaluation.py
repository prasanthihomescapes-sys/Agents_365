import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

from core import fingerprint
from agent_harness import a2a, evaluation as bridge, okf
from agent_harness.policy import LocalGrant
from agent_harness.runtime import MetadataInspector
from agent_harness.transaction import Journal, SKILL_VERSION, TaskBinding
from studio_model_evaluation import VERSION, EvaluationBlocked


def h(raw):
    return sha256(raw).hexdigest()


class ReceiptScorecard(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        journal = Journal(Path(root.name) / "local.db")
        now = datetime.now(timezone.utc)
        data = okf.concept("Reference", "An example", "Fact.\n")
        pin = h(data)
        class Source:
            def read(self, **_):
                return data
        self.plan = {"version": bridge.VERSION, "cases": []}
        self.suite = {"version": VERSION, "id": "inspection", "rubric_sha256": h(b"rubric"),
                      "cases": [{"id": "one", "expected": True}, {"id": "two", "expected": False}]}
        self.suite_pin = self.plan["suiteSha256"] = fingerprint(self.suite)
        self.run = {"version": VERSION, "suite_sha256": self.suite_pin, "source_commit": "1"*40,
                    "provider": "local", "model": "metadata", "origin": "fixture", "dispatch": "fixture",
                    "api_cost_usd_micros": None, "cost_evidence_sha256": None, "observations": []}
        self.plan["cohort"] = {k:self.run[k] for k in bridge.COHORT}
        self.replies = {}
        args = []
        for key in ("one", "two"):
            wire = a2a.request(key, "unit", "inspect-knowledge", pin)
            planning = h(b"host-plan")
            grant = LocalGrant("actor", "org", "unit", "inspect-knowledge", pin, now + timedelta(seconds=60))
            self.plan["cases"].append({"id":key, "principal":"actor", "tenant":"org", "task":"unit",
                "messageId":key, "skill":"inspect-knowledge", "skillVersion":SKILL_VERSION,
                "planningSha256":planning, "knowledgeSha256":pin, "requestSha256":h(wire),
                "adapter":"offline-metadata-v1", "positiveOutputSha256":h(a2a.canonical(
                    {"kind":"Reference", "title":"An example", "lineCount":1}))})
            args.append((key, wire, TaskBinding(grant, SKILL_VERSION, planning)))
        self.plan_pin = fingerprint(self.plan)
        for key, wire, binding in args:
            raw = journal.dispatch(wire, version=a2a.VERSION, tenant="org", principal="actor", binding=binding,
                                   source=Source(), adapter=MetadataInspector(), clock=lambda: now)
            self.replies[key] = raw
            self.run["observations"].append({"id":key, "predicted":True, "attempts":1, "evidence_sha256":h(raw)})

    def grade(self, baseline=None):
        return bridge.grade_receipts(self.suite, self.suite_pin, self.plan, self.plan_pin, self.run,
                                     fingerprint(self.run), self.replies, baseline=baseline)

    def test_transaction_to_model_card_with_baseline_and_missing_cases(self):
        baseline = (self.run.copy(), fingerprint(self.run), self.replies.copy())
        card = self.grade(baseline)
        self.assertEqual(card["accuracy"]["rate"], .5)
        self.assertEqual(card["precision"]["rate"], .5)
        self.assertEqual(card["reliability"]["first_attempt_completed"]["rate"], 1.)
        self.assertEqual(card["regression"]["status"], "compared")
        self.assertEqual(card["cost"]["api_status"], "unmeasured")
        self.assertTrue(card["human_review_required_for_promotion"])
        self.assertFalse(card["promotion_authorized"] or card["suggestion_generated"])
        self.run["observations"] = self.run["observations"][:1]
        del self.replies["two"]
        card = self.grade(baseline)
        self.assertEqual(card["missing_observations"], ["two"])
        self.assertEqual(card["regression"]["missing_pairs"], ["two"])

    def test_false_observer_claim_or_missing_bytes_blocks(self):
        self.run["observations"][0]["predicted"] = False
        with self.assertRaisesRegex(EvaluationBlocked, "prediction_not_supported"):
            self.grade()
        del self.replies["one"]
        with self.assertRaisesRegex(EvaluationBlocked, "receipt_inventory"):
            self.grade()

    def test_tampered_receipt_or_scope_blocks_even_with_recomputed_run_pin(self):
        self.replies["one"] += b" "
        self.run["observations"][0]["evidence_sha256"] = h(self.replies["one"])
        with self.assertRaisesRegex(EvaluationBlocked, "invalid_transaction_envelope"):
            self.grade()
        self.replies["one"] = self.replies["one"][:-1]
        self.run["observations"][0]["evidence_sha256"] = h(self.replies["one"])
        self.plan["cases"][0]["tenant"] = "elsewhere"
        with self.assertRaisesRegex(EvaluationBlocked, "unverified_evaluation_plan"):
            self.grade()
        self.plan_pin = fingerprint(self.plan)
        with self.assertRaisesRegex(EvaluationBlocked, "receipt_plan_scope_mismatch"):
            self.grade()

    def test_baseline_and_unverified_duplicate_cases_block(self):
        with self.assertRaisesRegex(EvaluationBlocked, "unverified_run_receipt"):
            self.grade((self.run, fingerprint(self.run), {"one": self.replies["two"], "two": self.replies["one"]}))
        self.plan["cases"][1].update(messageId="one")
        self.plan_pin = fingerprint(self.plan)
        with self.assertRaisesRegex(EvaluationBlocked, "duplicate_plan_transaction"):
            self.grade()

    def test_cost_claim_requires_matching_observer_artifact(self):
        self.run.update(api_cost_usd_micros=0, cost_evidence_sha256="a"*64)
        with self.assertRaisesRegex(EvaluationBlocked, "billing_evidence_missing"):
            self.grade()
        bill = {k:self.run[k] for k in ("source_commit", "provider", "model", "origin", "dispatch",
                                        "suite_sha256", "api_cost_usd_micros")}
        bill["observations_sha256"] = fingerprint(self.run["observations"])
        raw = a2a.canonical(bill)
        self.run["cost_evidence_sha256"] = h(raw)
        report = bridge.grade_receipts(self.suite, self.suite_pin, self.plan, self.plan_pin, self.run,
                                       fingerprint(self.run), self.replies, billing_evidence=raw)
        self.assertEqual(report["cost"]["api_status"], "recorded")

    def test_cannot_relabel_model_from_another_cohort(self):
        self.run["model"] = "unobserved-alternative"
        with self.assertRaisesRegex(EvaluationBlocked, "planned_model_route_mismatch"):
            self.grade()
