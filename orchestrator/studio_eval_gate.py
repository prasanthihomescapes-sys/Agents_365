"""Deterministic prospective grading for fixture rehearsals and frozen Studio cohorts.

Never suggests or promotes changes by itself. Fixture mode remains the default
rehearsal path. Frozen-cohort mode grades real training and prospective holdout
observations recorded by the skill registry.
"""
import hmac

from core import fingerprint
from studio_packet_verify import is_digest

VERSION = "studio-eval-v1"
MODE = "fixture_only"
COHORT_MODE = "frozen_cohort"
ALLOWED_MODES = (MODE, COHORT_MODE)
METRICS = ("correctness_quality", "efficiency", "reliability")
GATES = ("correctness", "policy", "provenance", "spend_limit")
MAX_CASES = 64
MAX_WINDOW = 7 * 86400
MIN_HOLDOUT = 3
MIN_TRAIN = 5


class EvalBlocked(ValueError):
    def __init__(self, code, *, missing=()):
        super().__init__(code)
        self.reason = code
        self.missing_evidence = tuple(missing)

    def outcome(self):
        return {"status": "evaluation_blocked", "reason": self.reason,
                "missing_evidence": list(self.missing_evidence), "suggestion_generated": False,
                "promotion_performed": False, "authorized": False, "release_authorized": False}


def need(ok, code, *, missing=()):
    if not ok:
        raise EvalBlocked(code, missing=missing)


def presence(**fields):
    missing = sorted(key for key, value in fields.items() if value is None)
    need(not missing, "missing_evaluation_evidence", missing=missing)


def fields(value, *keys):
    return isinstance(value, dict) and set(value) == set(keys)


def integer(value, lower, upper):
    return type(value) is int and lower <= value <= upper


def score_map(value):
    return fields(value, *METRICS) and all(integer(v, 0, 100) for v in value.values())


def ids(value, minimum):
    return (isinstance(value, list) and minimum <= len(value) <= MAX_CASES
            and all(is_digest(v) for v in value) and value == sorted(set(value)))


def pinned(value, pin, name):
    try:
        checked = is_digest(pin) and hmac.compare_digest(fingerprint(value), pin)
    except (TypeError, ValueError, RecursionError):
        checked = False
    need(checked, name)


def protocol_check(plan, owner_pin, now):
    need(fields(plan, "version", "mode", "subject_sha256", "grader_sha256", "feedback_sha256",
                "baseline_sha256", "weights", "targets", "max_plan_drift", "max_case_regression",
                "min_weighted_gain", "feedback_ids", "holdout_ids", "frozen_at", "expires_at"),
         "invalid_evaluation_protocol")
    need(plan["version"] == VERSION and plan["mode"] == MODE
         and all(is_digest(plan[k]) for k in ("subject_sha256", "grader_sha256", "feedback_sha256", "baseline_sha256"))
         and score_map(plan["weights"]) and sum(plan["weights"].values()) == 100
         and score_map(plan["targets"]) and integer(plan["max_plan_drift"], 0, 100)
         and integer(plan["max_case_regression"], 0, 100)
         and integer(plan["min_weighted_gain"], 1, 100)
         and ids(plan["feedback_ids"], 1) and ids(plan["holdout_ids"], MIN_HOLDOUT),
         "invalid_evaluation_protocol")
    need(not set(plan["feedback_ids"]) & set(plan["holdout_ids"]), "feedback_contaminated_holdout")
    need(integer(now, 0, 10**12) and integer(plan["frozen_at"], 0, 10**12)
         and integer(plan["expires_at"], 0, 10**12)
         and 0 < plan["expires_at"] - plan["frozen_at"] <= MAX_WINDOW
         and plan["frozen_at"] <= now < plan["expires_at"], "evaluation_protocol_not_current")
    pinned(plan, owner_pin, "evaluation_protocol_provenance_unverified")


def observed(report, pin, side, artifact, plan, plan_pin, now):
    need(fields(report, "version", "mode", "side", "protocol_sha256", "subject_sha256", "artifact_sha256",
                "grader_sha256", "observed_at", "cases"), "invalid_observation")
    need((report["version"], report["mode"], report["side"], report["subject_sha256"], report["grader_sha256"],
          report["artifact_sha256"], report["protocol_sha256"]) ==
         (VERSION, MODE, side, plan["subject_sha256"], plan["grader_sha256"], artifact, plan_pin),
         "observation_scope_or_source_mismatch")
    need(integer(report["observed_at"], plan["frozen_at"] + 1, now), "observation_not_prospective")
    rows = report["cases"]
    need(isinstance(rows, list) and len(rows) <= MAX_CASES, "invalid_holdout_observation")
    seen = {}
    for row in rows:
        need(fields(row, "id", "metrics", "gates") and is_digest(row["id"]) and row["id"] not in seen,
             "invalid_or_duplicate_holdout_case")
        need(score_map(row["metrics"]) and fields(row["gates"], *GATES)
             and all(type(flag) is bool for flag in row["gates"].values()), "invalid_holdout_result")
        seen[row["id"]] = row
    missing = sorted(set(plan["holdout_ids"]) - set(seen))
    need(not missing, "missing_holdout_cases", missing=missing)
    need(set(seen) == set(plan["holdout_ids"]), "unexpected_holdout_case")
    pinned(report, pin, "observation_provenance_unverified")
    return seen


def grade(plan, plan_pin, baseline, baseline_pin, candidate, candidate_pin, expected_candidate_sha256, *, now):
    """Compare two independently anchored reports against a prospectively frozen policy."""
    presence(plan=plan, plan_pin=plan_pin, baseline=baseline, baseline_pin=baseline_pin,
             candidate=candidate, candidate_pin=candidate_pin, candidate_sha256=expected_candidate_sha256)
    protocol_check(plan, plan_pin, now)
    need(is_digest(expected_candidate_sha256) and expected_candidate_sha256 != plan["baseline_sha256"],
         "invalid_candidate_comparison")
    old = observed(baseline, baseline_pin, "baseline", plan["baseline_sha256"], plan, plan_pin, now)
    new = observed(candidate, candidate_pin, "candidate", expected_candidate_sha256, plan, plan_pin, now)
    need(baseline["observed_at"] <= candidate["observed_at"], "holdout_comparison_out_of_order")
    count = len(new)
    weights = plan["weights"]
    den = 100 * count
    weighted = lambda row: sum(weights[k] * row["metrics"][k] for k in METRICS)
    old_total = sum(map(weighted, old.values()))
    new_total = sum(map(weighted, new.values()))
    gate_failures = sorted({k for source in (old, new) for row in source.values()
                            for k in GATES if not row["gates"][k]})
    regressions = [case for case in sorted(new)
                   if any(old[case]["metrics"][k] - new[case]["metrics"][k] > plan["max_case_regression"]
                          for k in METRICS)]
    sums = {k: sum(row["metrics"][k] for row in new.values()) for k in METRICS}
    drift = sorted(k for k in METRICS
                   if abs(sums[k] - plan["targets"][k] * count) > plan["max_plan_drift"] * count)
    blockers = (["required_gate_failed"] if gate_failures else []) + (["case_regression"] if regressions else [])
    if drift:
        blockers.append("planned_outcome_drift")
    if new_total - old_total < plan["min_weighted_gain"] * den:
        blockers.append("insufficient_holdout_gain")
    return {
        "version": VERSION, "mode": MODE, "status": "not_qualified" if blockers else "qualified_evidence_only",
        "protocol_sha256": plan_pin, "baseline_receipt_sha256": baseline_pin,
        "candidate_receipt_sha256": candidate_pin, "candidate_sha256": expected_candidate_sha256,
        "observed_at": candidate["observed_at"], "expires_at": plan["expires_at"], "blockers": blockers,
        "failed_gates": gate_failures, "case_regressions": len(regressions), "drift_metrics": drift,
        "holdout_count": count, "weighted_denominator": den, "baseline_numerator": old_total,
        "candidate_numerator": new_total, "suggestion_generated": False, "promotion_performed": False,
        "authorized": False, "release_authorized": False,
    }


def approval_check(approval, pin, stage, evaluation_pin, proposal, prior, earliest, now, mode=MODE):
    need(fields(approval, "version", "mode", "stage", "evaluation_sha256", "proposal_sha256",
                "investigation_pin", "approved_at", "expires_at"), "invalid_owner_approval")
    need((approval["version"], approval["mode"], approval["stage"], approval["evaluation_sha256"],
          approval["proposal_sha256"], approval["investigation_pin"]) ==
         (VERSION, mode, stage, evaluation_pin, proposal, prior), "approval_scope_or_stage_mismatch")
    need(integer(approval["approved_at"], earliest, now) and integer(approval["expires_at"], now + 1, 10**12)
         and approval["expires_at"] - approval["approved_at"] <= MAX_WINDOW, "owner_approval_not_current")
    pinned(approval, pin, "owner_approval_provenance_unverified")


def learning_gate(evaluation, evaluation_pin, investigation, investigation_pin, *, stage, now,
                  promotion=None, promotion_pin=None, proposal_sha256=None):
    """Simulate distinct human decisions. No suggestion or promotion is performed here."""
    need(stage in ("investigate", "promote"), "unknown_learning_stage")
    presence(evaluation=evaluation, evaluation_pin=evaluation_pin, investigation=investigation,
             investigation_pin=investigation_pin)
    if stage == "promote":
        presence(promotion=promotion, promotion_pin=promotion_pin, proposal_sha256=proposal_sha256)
    pinned(evaluation, evaluation_pin, "evaluation_provenance_unverified")
    mode = evaluation.get("mode") if isinstance(evaluation, dict) else None
    need(isinstance(evaluation, dict) and evaluation.get("version") == VERSION and mode in ALLOWED_MODES
         and evaluation.get("status") == "qualified_evidence_only" and evaluation.get("blockers") == []
         and evaluation.get("authorized") is False and evaluation.get("release_authorized") is False,
         "evaluation_not_qualified")
    need(integer(now, 0, 10**12) and integer(evaluation.get("observed_at"), 0, now)
         and integer(evaluation.get("expires_at"), now + 1, 10**12), "learning_evidence_not_current")
    approval_check(investigation, investigation_pin, "investigate", evaluation_pin, None, None,
                   evaluation["observed_at"], now, mode=mode)
    if stage == "promote":
        need(is_digest(proposal_sha256), "invalid_proposal_reference")
        need(promotion_pin != investigation_pin, "separate_promotion_approval_required")
        approval_check(promotion, promotion_pin, "promote", evaluation_pin, proposal_sha256,
                       investigation_pin, investigation["approved_at"] + 1, now, mode=mode)
    status = "fixture_gate_passed" if mode == MODE else "cohort_gate_passed"
    return {"status": status, "stage": stage, "evaluation_sha256": evaluation_pin,
            "suggestion_generated": False, "promotion_performed": False,
            "authorized": False, "release_authorized": False}


def cohort_ids(value, minimum):
    return (isinstance(value, list) and minimum <= len(value) <= MAX_CASES
            and all(is_digest(v) for v in value) and value == sorted(set(value)))


def cohort_protocol_check(plan, owner_pin, now):
    need(fields(plan, "version", "mode", "subject_sha256", "grader_sha256", "baseline_sha256",
                "weights", "targets", "max_plan_drift", "max_case_regression", "min_weighted_gain",
                "feedback_ids", "holdout_ids", "proposal_watermark", "frozen_at", "expires_at"),
         "invalid_evaluation_protocol")
    need(plan["version"] == VERSION and plan["mode"] == COHORT_MODE
         and all(is_digest(plan[k]) for k in ("subject_sha256", "grader_sha256", "baseline_sha256"))
         and score_map(plan["weights"]) and sum(plan["weights"].values()) == 100
         and score_map(plan["targets"]) and integer(plan["max_plan_drift"], 0, 100)
         and integer(plan["max_case_regression"], 0, 100)
         and integer(plan["min_weighted_gain"], 0, 100)
         and cohort_ids(plan["feedback_ids"], MIN_TRAIN) and cohort_ids(plan["holdout_ids"], MIN_HOLDOUT)
         and integer(plan["proposal_watermark"], 0, 10**12),
         "invalid_evaluation_protocol")
    need(not set(plan["feedback_ids"]) & set(plan["holdout_ids"]), "feedback_contaminated_holdout")
    need(integer(now, 0, 10**12) and integer(plan["frozen_at"], 0, 10**12)
         and integer(plan["expires_at"], 0, 10**12)
         and 0 < plan["expires_at"] - plan["frozen_at"] <= MAX_WINDOW
         and plan["frozen_at"] <= now < plan["expires_at"], "evaluation_protocol_not_current")
    pinned(plan, owner_pin, "evaluation_protocol_provenance_unverified")


def cohort_observed(report, pin, side, artifact, plan, plan_pin, now):
    need(fields(report, "version", "mode", "side", "protocol_sha256", "subject_sha256", "artifact_sha256",
                "grader_sha256", "observed_at", "cases"), "invalid_observation")
    need((report["version"], report["mode"], report["side"], report["subject_sha256"], report["grader_sha256"],
          report["artifact_sha256"], report["protocol_sha256"]) ==
         (VERSION, COHORT_MODE, side, plan["subject_sha256"], plan["grader_sha256"], artifact, plan_pin),
         "observation_scope_or_source_mismatch")
    need(integer(report["observed_at"], plan["frozen_at"] + 1, now), "observation_not_prospective")
    rows = report["cases"]
    need(isinstance(rows, list) and len(rows) <= MAX_CASES, "invalid_holdout_observation")
    seen = {}
    for row in rows:
        need(fields(row, "id", "metrics", "gates", "submitted_at") and is_digest(row["id"]) and row["id"] not in seen,
             "invalid_or_duplicate_holdout_case")
        need(score_map(row["metrics"]) and fields(row["gates"], *GATES)
             and all(type(flag) is bool for flag in row["gates"].values())
             and integer(row["submitted_at"], plan["proposal_watermark"] + 1, now),
             "holdout_not_prospective")
        seen[row["id"]] = row
    missing = sorted(set(plan["holdout_ids"]) - set(seen))
    need(not missing, "missing_holdout_cases", missing=missing)
    need(set(seen) == set(plan["holdout_ids"]), "unexpected_holdout_case")
    pinned(report, pin, "observation_provenance_unverified")
    return seen


def cohort_grade(plan, plan_pin, baseline, baseline_pin, candidate, candidate_pin, expected_candidate_sha256, *, now):
    """Grade a candidate skill against frozen training IDs and prospective holdouts."""
    presence(plan=plan, plan_pin=plan_pin, baseline=baseline, baseline_pin=baseline_pin,
             candidate=candidate, candidate_pin=candidate_pin, candidate_sha256=expected_candidate_sha256)
    cohort_protocol_check(plan, plan_pin, now)
    need(is_digest(expected_candidate_sha256) and expected_candidate_sha256 != plan["baseline_sha256"],
         "invalid_candidate_comparison")
    old = cohort_observed(baseline, baseline_pin, "baseline", plan["baseline_sha256"], plan, plan_pin, now)
    new = cohort_observed(candidate, candidate_pin, "candidate", expected_candidate_sha256, plan, plan_pin, now)
    need(baseline["observed_at"] <= candidate["observed_at"], "holdout_comparison_out_of_order")
    count = len(new)
    weights = plan["weights"]
    den = 100 * count
    weighted = lambda row: sum(weights[k] * row["metrics"][k] for k in METRICS)
    old_total = sum(map(weighted, old.values()))
    new_total = sum(map(weighted, new.values()))
    gate_failures = sorted({k for source in (old, new) for row in source.values()
                            for k in GATES if not row["gates"][k]})
    regressions = [case for case in sorted(new)
                   if any(old[case]["metrics"][k] - new[case]["metrics"][k] > plan["max_case_regression"]
                          for k in METRICS)]
    sums = {k: sum(row["metrics"][k] for row in new.values()) for k in METRICS}
    drift = sorted(k for k in METRICS
                   if abs(sums[k] - plan["targets"][k] * count) > plan["max_plan_drift"] * count)
    blockers = (["required_gate_failed"] if gate_failures else []) + (["case_regression"] if regressions else [])
    if drift:
        blockers.append("planned_outcome_drift")
    if new_total - old_total < plan["min_weighted_gain"] * den:
        blockers.append("insufficient_holdout_gain")
    return {
        "version": VERSION, "mode": COHORT_MODE, "status": "not_qualified" if blockers else "qualified_evidence_only",
        "protocol_sha256": plan_pin, "baseline_receipt_sha256": baseline_pin,
        "candidate_receipt_sha256": candidate_pin, "candidate_sha256": expected_candidate_sha256,
        "observed_at": candidate["observed_at"], "expires_at": plan["expires_at"], "blockers": blockers,
        "failed_gates": gate_failures, "case_regressions": len(regressions), "drift_metrics": drift,
        "holdout_count": count, "weighted_denominator": den, "baseline_numerator": old_total,
        "candidate_numerator": new_total, "suggestion_generated": False, "promotion_performed": False,
        "authorized": False, "release_authorized": False,
    }
