"""Read-only bridge between transactional A2A receipts and Studio's binary scorecard.

The host supplies the pre-execution plan pin, suite pin, and an independently
recorded run pin (including route, attempts and optional metering reference).
A digest is an integrity check, not a signature. The binary prediction in
this profile means "returned the predeclared positive output digest".
No production decisions or promotion APIs are exposed.
"""
from hashlib import sha256
import json

from core import fingerprint
from studio_model_evaluation import EvaluationBlocked, evaluate, need, observations, reference
from studio_packet_verify import is_digest, keys

from .a2a import canonical, response
from .policy import Blocked, identifier

VERSION = "harness-receipt-evaluation@1"
SCOPE = ("tenant", "principal", "task", "messageId", "adapter", "skill", "skillVersion",
         "planningSha256", "knowledgeSha256", "requestSha256")
COHORT = ("provider", "model", "origin", "dispatch")
CASE = {*SCOPE, "id", "positiveOutputSha256"}


def _cases(plan, pin, expected, suite_pin):
    need(keys(plan, {"version", "suiteSha256", "cohort", "cases"}) and is_digest(pin)
         and fingerprint(plan) == pin, "unverified_evaluation_plan")
    need(plan["version"] == VERSION and plan["suiteSha256"] == suite_pin
         and keys(plan["cohort"], set(COHORT)) and type(plan["cases"]) is list and len(plan["cases"]) == len(expected),
         "evaluation_plan_scope_mismatch")
    result, identities = {}, set()
    for case in plan["cases"]:
        need(keys(case, CASE) and type(case["id"]) is str and case["id"] in expected
             and case["id"] not in result, "invalid_plan_case")
        try:
            for field in ("tenant", "principal", "task", "messageId", "adapter", "skill"):
                identifier(case[field])
        except Blocked as exc:
            raise EvaluationBlocked("invalid_plan_scope") from exc
        need(type(case["skillVersion"]) is str and 0 < len(case["skillVersion"]) <= 120
             and all(is_digest(case[k]) for k in CASE if k.endswith("Sha256")), "invalid_plan_scope")
        identity = (case["tenant"], case["task"], case["messageId"])
        need(identity not in identities, "duplicate_plan_transaction")
        identities.add(identity)
        result[case["id"]] = case
    return result


def _verify_run(suite_pin, expected, cases, cohort, run, run_pin, receipts, billing_evidence):
    rows = observations(run, run_pin, suite_pin, expected)
    need(all(run[k] == cohort[k] for k in COHORT), "planned_model_route_mismatch")
    need(type(receipts) is dict and receipts.keys() == rows.keys(), "receipt_inventory_mismatch")
    cost = run["api_cost_usd_micros"]
    if cost is None:
        need(billing_evidence is None, "unexpected_billing_evidence")
    else:
        # A cost reference without the actual observer evidence cannot support a cost claim.
        bill = {k: run[k] for k in ("source_commit", "provider", "model", "origin", "dispatch",
                                    "suite_sha256", "api_cost_usd_micros")}
        bill["observations_sha256"] = fingerprint(run["observations"])
        need(type(billing_evidence) is bytes and billing_evidence == canonical(bill)
             and sha256(billing_evidence).hexdigest() == run["cost_evidence_sha256"],
             "billing_evidence_missing_or_unverified")
    for key, row in rows.items():
        raw, case = receipts[key], cases[key]
        need(type(raw) is bytes and 0 < len(raw) <= 256 * 1024
             and sha256(raw).hexdigest() == row["evidence_sha256"], "unverified_run_receipt")
        try:
            entry = json.loads(raw)["message"]["parts"][0]["data"]
            # Require exactly the canonical envelope emitted by the transaction journal,
            # including its computed response identity; reject duplicate JSON keys.
            need(type(entry) is dict and response(case["messageId"], entry) == raw,
                 "invalid_transaction_envelope")
            need(entry.get("authority") == "none" and entry.get("contractVersion") == "agents365-harness@1"
                 and all(entry.get(k) == case[k] for k in SCOPE), "receipt_plan_scope_mismatch")
            actual = sha256(canonical(entry["output"])).hexdigest()
            need(actual == entry.get("outputSha256"), "receipt_output_mismatch")
            need(row["predicted"] is (actual == case["positiveOutputSha256"]),
                 "prediction_not_supported_by_receipt")
        except (KeyError, IndexError, TypeError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise EvaluationBlocked("invalid_transaction_envelope") from exc


def grade_receipts(suite, suite_pin, plan, plan_pin, run, run_pin, receipts, *, baseline=None, billing_evidence=None,
                   baseline_billing_evidence=None):
    """Score receipt-backed observations only. Baseline is (run, run_pin, receipts).

    Missing transactions must be omitted, never represented as successful
    attempts. A pre-pinned plan fixes the interpretation for both runs.
    Attempts/route/cost belong to the independent observer's pinned run;
    the journal alone does not prove billing, the vendor model actually used,
    or the number of model invocations. Billing bytes are an observer's
    canonical scoped metering artifact, not independent vendor attestation.
    """
    expected = reference(suite, suite_pin)
    cases = _cases(plan, plan_pin, expected, suite_pin)
    _verify_run(suite_pin, expected, cases, plan["cohort"], run, run_pin, receipts, billing_evidence)
    prior = prior_pin = None
    need(baseline is not None or baseline_billing_evidence is None, "unexpected_baseline_billing_evidence")
    if baseline is not None:
        need(type(baseline) in (tuple, list) and len(baseline) == 3, "invalid_baseline_inputs")
        prior, prior_pin, prior_receipts = baseline
        _verify_run(suite_pin, expected, cases, plan["cohort"], prior, prior_pin, prior_receipts, baseline_billing_evidence)
    card = evaluate(suite, suite_pin, run, run_pin, prior, prior_pin)
    return {**card, "plan_sha256": plan_pin, "receipt_profile": VERSION,
            "verified_receipts": len(receipts), "suggestion_generated": False,
            "human_review_required_for_promotion": True}
