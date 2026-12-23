import copy
import unittest

from core import fingerprint
from studio_eval_gate import (
    COHORT_MODE, EvalBlocked, GATES, METRICS, MODE, VERSION, cohort_grade, grade, learning_gate,
)


class ProspectiveEvalTests(unittest.TestCase):
    def setUp(self):
        self.holdout = [str(i) * 64 for i in range(1, 4)]
        self.baseline_id, self.candidate_id = "a" * 64, "b" * 64
        self.plan = {
            "version": VERSION, "mode": MODE, "subject_sha256": "c" * 64, "grader_sha256": "d" * 64,
            "feedback_sha256": "e" * 64, "baseline_sha256": self.baseline_id,
            "weights": dict(zip(METRICS, (50, 30, 20))), "targets": dict.fromkeys(METRICS, 90),
            "max_plan_drift": 2, "max_case_regression": 0, "min_weighted_gain": 2,
            "feedback_ids": ["f" * 64], "holdout_ids": self.holdout, "frozen_at": 10, "expires_at": 100,
        }
        self.pin = fingerprint(self.plan)
        self.base = self.report("baseline", self.baseline_id, 80, 12)
        self.candidate = self.report("candidate", self.candidate_id, 90, 14)

    def report(self, side, artifact, score, observed_at):
        return {"version": VERSION, "mode": MODE, "side": side, "protocol_sha256": self.pin,
                "subject_sha256": self.plan["subject_sha256"], "artifact_sha256": artifact,
                "grader_sha256": self.plan["grader_sha256"], "observed_at": observed_at, "cases": [
                    {"id": case, "metrics": dict.fromkeys(METRICS, score), "gates": dict.fromkeys(GATES, True)}
                    for case in self.holdout]}

    def assess(self, **params):
        defaults = {"plan": self.plan, "plan_pin": self.pin, "baseline": self.base,
                    "baseline_pin": fingerprint(self.base), "candidate": self.candidate,
                    "candidate_pin": fingerprint(self.candidate), "expected_candidate_sha256": self.candidate_id,
                    "now": 20}
        return grade(**{**defaults, **params})

    def test_proven_gain_is_evidence_only_and_deterministic(self):
        result = self.assess()
        self.assertEqual(result, self.assess())
        self.assertEqual(result["status"], "qualified_evidence_only")
        self.assertEqual(result["baseline_numerator"], 24000)
        self.assertEqual(result["candidate_numerator"], 27000)
        self.assertFalse(result["authorized"])
        self.assertFalse(result["suggestion_generated"])
        self.assertFalse(result["promotion_performed"])

    def test_frozen_metric_weights_change_exact_weighted_score(self):
        for case in self.candidate["cases"]:
            case["metrics"]["efficiency"] = 88
        result = self.assess()
        self.assertEqual(result["candidate_numerator"], 26820)
        self.assertEqual(result["blockers"], [])
        changed = copy.deepcopy(self.plan)
        changed["weights"] = dict(zip(METRICS, (70, 10, 20)))
        with self.assertRaisesRegex(EvalBlocked, "evaluation_protocol_provenance_unverified"):
            self.assess(plan=changed)

    def test_required_gate_failure_cannot_be_averaged_away(self):
        self.candidate["cases"][0]["gates"]["provenance"] = False
        result = self.assess()
        self.assertIn("required_gate_failed", result["blockers"])
        self.assertEqual(result["failed_gates"], ["provenance"])
        self.assertEqual(result["status"], "not_qualified")

    def test_per_case_regression_and_plan_drift_are_separate(self):
        self.candidate["cases"][0]["metrics"]["efficiency"] = 70
        result = self.assess()
        self.assertIn("case_regression", result["blockers"])
        self.assertIn("planned_outcome_drift", result["blockers"])
        self.assertEqual(result["case_regressions"], 1)
        self.assertEqual(result["drift_metrics"], ["efficiency"])

    def test_planned_outcome_drift_detects_large_unexpected_gain(self):
        for case in self.candidate["cases"]:
            case["metrics"]["reliability"] = 99
        result = self.assess()
        self.assertEqual(result["blockers"], ["planned_outcome_drift"])

    def test_no_gain_remains_unqualified_even_with_good_baseline(self):
        for case in self.base["cases"]:
            case["metrics"] = dict.fromkeys(METRICS, 89)
        self.assertEqual(self.assess()["blockers"], ["insufficient_holdout_gain"])

    def test_training_and_holdout_must_be_disjoint_and_observations_prospective(self):
        contaminated = {**self.plan, "feedback_ids": [self.holdout[0]]}
        with self.assertRaisesRegex(EvalBlocked, "feedback_contaminated_holdout"):
            self.assess(plan=contaminated, plan_pin=fingerprint(contaminated))
        self.candidate["observed_at"] = self.plan["frozen_at"]
        with self.assertRaisesRegex(EvalBlocked, "observation_not_prospective"):
            self.assess()

    def test_missing_or_duplicate_cases_are_explicitly_rejected(self):
        omitted = self.candidate["cases"].pop()
        with self.assertRaisesRegex(EvalBlocked, "missing_holdout_cases") as error:
            self.assess()
        self.assertEqual(error.exception.outcome()["missing_evidence"], [omitted["id"]])
        self.candidate["cases"].append(self.candidate["cases"][0])
        with self.assertRaisesRegex(EvalBlocked, "invalid_or_duplicate_holdout_case"):
            self.assess()

    def test_same_candidate_stale_protocol_and_untrusted_observation_are_denied(self):
        for override, code in (
            ({"expected_candidate_sha256": self.baseline_id}, "invalid_candidate_comparison"),
            ({"now": 100}, "evaluation_protocol_not_current"),
            ({"candidate_pin": "1" * 64}, "observation_provenance_unverified"),
            ({"baseline": None, "baseline_pin": None}, "missing_evaluation_evidence"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(EvalBlocked, code):
                self.assess(**override)
        self.candidate["grader_sha256"] = "2" * 64
        with self.assertRaisesRegex(EvalBlocked, "observation_scope_or_source_mismatch"):
            self.assess()

    def approval(self, stage, evaluation_pin, earlier=None, proposed=None, at=16):
        return {"version": VERSION, "mode": MODE, "stage": stage, "evaluation_sha256": evaluation_pin,
                "proposal_sha256": proposed, "investigation_pin": earlier, "approved_at": at, "expires_at": 40}

    def test_separate_pins_can_only_rehearse_investigation_and_promotion(self):
        evidence = self.assess()
        pin = fingerprint(evidence)
        inquiry = self.approval("investigate", pin)
        first = fingerprint(inquiry)
        gain = learning_gate(evidence, pin, inquiry, first, stage="investigate", now=20)
        self.assertFalse(gain["suggestion_generated"])
        self.assertFalse(gain["authorized"])
        proposal = "5" * 64
        promotion = self.approval("promote", pin, first, proposal, at=17)
        with self.assertRaisesRegex(EvalBlocked, "separate_promotion_approval_required"):
            learning_gate(evidence, pin, inquiry, first, stage="promote", now=20, promotion=inquiry,
                          promotion_pin=first, proposal_sha256=proposal)
        output = learning_gate(evidence, pin, inquiry, first, stage="promote", now=20, promotion=promotion,
                               promotion_pin=fingerprint(promotion), proposal_sha256=proposal)
        self.assertEqual(output["status"], "fixture_gate_passed")
        self.assertFalse(output["promotion_performed"])
        self.assertFalse(output["release_authorized"])
        with self.assertRaisesRegex(EvalBlocked, "approval_scope_or_stage_mismatch"):
            learning_gate(evidence, pin, inquiry, first, stage="promote", now=20, promotion=promotion,
                          promotion_pin=fingerprint(promotion), proposal_sha256="6" * 64)

    def test_absence_or_expiry_of_investigation_approval_blocks_even_proven_gain(self):
        evidence = self.assess()
        pin = fingerprint(evidence)
        with self.assertRaisesRegex(EvalBlocked, "missing_evaluation_evidence") as error:
            learning_gate(evidence, pin, None, None, stage="investigate", now=20)
        self.assertEqual(error.exception.outcome()["missing_evidence"], ["investigation", "investigation_pin"])
        inquiry = self.approval("investigate", pin)
        with self.assertRaisesRegex(EvalBlocked, "owner_approval_not_current"):
            learning_gate(evidence, pin, inquiry, fingerprint(inquiry), stage="investigate", now=40)

    def test_approval_cannot_rescue_a_failed_evaluation(self):
        self.candidate["cases"][0]["gates"]["policy"] = False
        evidence = self.assess()
        pin = fingerprint(evidence)
        inquiry = self.approval("investigate", pin)
        with self.assertRaisesRegex(EvalBlocked, "evaluation_not_qualified"):
            learning_gate(evidence, pin, inquiry, fingerprint(inquiry), stage="investigate", now=20)


class FrozenCohortEvalTests(unittest.TestCase):
    def setUp(self):
        self.holdout = [str(i) * 64 for i in range(1, 4)]
        self.feedback = [str(i) * 64 for i in range(4, 9)]
        self.baseline_id, self.candidate_id = "a" * 64, "b" * 64
        self.plan = {
            "version": VERSION, "mode": COHORT_MODE, "subject_sha256": self.candidate_id,
            "grader_sha256": "d" * 64, "baseline_sha256": self.baseline_id,
            "weights": dict(zip(METRICS, (50, 30, 20))), "targets": dict.fromkeys(METRICS, 100),
            "max_plan_drift": 0, "max_case_regression": 0, "min_weighted_gain": 0,
            "feedback_ids": self.feedback, "holdout_ids": self.holdout, "proposal_watermark": 8,
            "frozen_at": 10, "expires_at": 100,
        }
        self.pin = fingerprint(self.plan)
        self.base = self.report("baseline", self.baseline_id, 100, 12)
        self.candidate = self.report("candidate", self.candidate_id, 100, 14)

    def report(self, side, artifact, score, observed_at):
        return {"version": VERSION, "mode": COHORT_MODE, "side": side, "protocol_sha256": self.pin,
                "subject_sha256": self.plan["subject_sha256"], "artifact_sha256": artifact,
                "grader_sha256": self.plan["grader_sha256"], "observed_at": observed_at, "cases": [
                    {"id": case, "metrics": dict.fromkeys(METRICS, score), "gates": dict.fromkeys(GATES, True),
                     "submitted_at": 9}
                    for case in self.holdout]}

    def assess(self, **params):
        defaults = {"plan": self.plan, "plan_pin": self.pin, "baseline": self.base,
                    "baseline_pin": fingerprint(self.base), "candidate": self.candidate,
                    "candidate_pin": fingerprint(self.candidate), "expected_candidate_sha256": self.candidate_id,
                    "now": 20}
        return cohort_grade(**{**defaults, **params})

    def test_equal_holdout_scores_qualify_without_gain(self):
        result = self.assess()
        self.assertEqual(result["status"], "qualified_evidence_only")
        self.assertEqual(result["mode"], COHORT_MODE)
        self.assertFalse(result["promotion_performed"])

    def test_prewatermark_holdout_is_rejected(self):
        self.candidate["cases"][0]["submitted_at"] = 8
        with self.assertRaisesRegex(EvalBlocked, "holdout_not_prospective"):
            self.assess()

    def test_cohort_learning_gate_requires_separate_promotion_approval(self):
        evidence = self.assess()
        pin = fingerprint(evidence)
        inquiry = {"version": VERSION, "mode": COHORT_MODE, "stage": "investigate",
                   "evaluation_sha256": pin, "proposal_sha256": None, "investigation_pin": None,
                   "approved_at": 16, "expires_at": 40}
        first = fingerprint(inquiry)
        self.assertEqual(learning_gate(evidence, pin, inquiry, first, stage="investigate", now=20)["status"],
                         "cohort_gate_passed")
        promotion = {**inquiry, "stage": "promote", "proposal_sha256": self.candidate_id,
                     "investigation_pin": first, "approved_at": 17}
        output = learning_gate(evidence, pin, inquiry, first, stage="promote", now=20, promotion=promotion,
                               promotion_pin=fingerprint(promotion), proposal_sha256=self.candidate_id)
        self.assertEqual(output["status"], "cohort_gate_passed")
        self.assertFalse(output["promotion_performed"])


if __name__ == "__main__":
    unittest.main()
