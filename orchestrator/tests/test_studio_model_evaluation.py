import unittest

from core import fingerprint
from studio_model_evaluation import EvaluationBlocked, VERSION, evaluate

DIGEST = "a" * 64


class ModelEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.suite = {"version": VERSION, "id": "scope-reviews", "rubric_sha256": DIGEST,
                      "cases": [{"id": k, "expected": v} for k, v in
                                (("A", True), ("B", False), ("C", False), ("D", True))]}
        self.pin = fingerprint(self.suite)

    def run_record(self, rows, **changes):
        return {"version": VERSION, "suite_sha256": self.pin, "source_commit": "a" * 40,
                "provider": "openai", "model": "test-model", "origin": "chatgpt", "dispatch": "operator_replay",
                "api_cost_usd_micros": 0, "cost_evidence_sha256": DIGEST,
                "observations": [{"id": k, "predicted": v, "attempts": n, "evidence_sha256": DIGEST}
                                 for k, v, n in rows], **changes}

    def compare(self, run, baseline=None):
        return evaluate(self.suite, self.pin, run, fingerprint(run),
                        baseline, fingerprint(baseline) if baseline is not None else None)

    def test_accuracy_precision_reliability_and_regression_are_independent(self):
        baseline = self.run_record([("A", True, 1), ("B", False, 1), ("C", False, 1), ("D", True, 1)])
        later = self.run_record([("A", True, 1), ("B", True, 1), ("C", False, 2)], source_commit="b" * 40)
        result = self.compare(later, baseline)
        self.assertEqual(result["precision"], {"count": 1, "total": 2, "rate": 0.5})
        self.assertEqual(result["accuracy"], {"count": 2, "total": 3, "rate": 0.666667})
        self.assertEqual(result["reliability"]["first_attempt_completed"]["count"], 2)
        self.assertEqual(result["reliability"]["scheduled_cases"], 4)
        self.assertEqual(result["missing_observations"], ["D"])
        self.assertEqual(result["regression"]["correctness_regressions"], ["B"])
        self.assertEqual(result["regression"]["first_pass_reliability_regressions"], ["C"])
        self.assertEqual(result["regression"]["missing_pairs"], ["D"])
        self.assertFalse(result["release_authorized"])

    def test_real_chatgpt_and_future_api_use_same_schema_but_not_same_regression_cohort(self):
        current = self.run_record([("A", True, 1)])
        future = self.run_record([("A", True, 1)], provider="another-provider", origin="api",
                                 dispatch="automated", api_cost_usd_micros=1500)
        report = self.compare(future, current)
        self.assertEqual(report["cost"]["api_cost_usd_micros"], 1500)
        self.assertEqual(report["regression"]["status"], "not_comparable")
        self.assertIsNone(self.compare(current)["cost"]["chatgpt_subscription_cost_usd_micros"])
        self.assertFalse(report["promotion_authorized"])
        self.assertFalse(report["routing_authorized"])

    def test_absence_and_unreturned_results_do_not_turn_into_scores(self):
        result = self.compare(self.run_record([("A", None, 1)], api_cost_usd_micros=None,
                                              cost_evidence_sha256=None))
        self.assertEqual(result["cost"]["api_status"], "unmeasured")
        self.assertIsNone(result["precision"]["rate"])
        self.assertIsNone(result["accuracy"]["rate"])
        self.assertEqual(result["reliability"]["first_attempt_completed"]["rate"], 0)
        self.assertEqual(result["reliability"]["failed_to_return_result"], ["A"])
        self.assertEqual(result["regression"]["status"], "baseline_not_supplied")

    def test_unpinned_wrong_suite_and_duplicate_or_unmetered_claim_rejected(self):
        run = self.run_record([("A", True, 1)])
        with self.assertRaisesRegex(EvaluationBlocked, "run_unverified"):
            evaluate(self.suite, self.pin, run, "f" * 64)
        with self.assertRaisesRegex(EvaluationBlocked, "reference_unverified"):
            evaluate(self.suite, "f" * 64, run, fingerprint(run))
        for changes, code in (
            ({"suite_sha256": "f" * 64}, "run_scope_mismatch"),
            ({"observations": run["observations"] * 2}, "invalid_run_case"),
            ({"cost_evidence_sha256": None}, "unverified_cost"),
            ({"api_cost_usd_micros": 1}, "unverified_cost"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(EvaluationBlocked, code):
                self.compare({**run, **changes})
