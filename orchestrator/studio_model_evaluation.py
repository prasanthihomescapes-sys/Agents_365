"""Offline evaluator shared by real ChatGPT runs, API adapters, and fixtures."""
import argparse
import hmac
import json
import re
from pathlib import Path

from core import fingerprint
from studio_packet_verify import is_digest, keys, load_packet

VERSION = "studio-model-evaluation-v1"
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,119}")
COMMIT = re.compile(r"[0-9a-f]{40}")
SUITE = {"version", "id", "rubric_sha256", "cases"}
RUN = {"version", "suite_sha256", "source_commit", "provider", "model", "origin", "dispatch",
       "api_cost_usd_micros", "cost_evidence_sha256", "observations"}
CASE = {"id", "expected"}
OBS = {"id", "predicted", "attempts", "evidence_sha256"}


class EvaluationBlocked(ValueError):
    """Evidence is incomplete in a way that makes a report unsafe."""


def need(value, code):
    if not value:
        raise EvaluationBlocked(code)


def matches(value, pattern=IDENTIFIER):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def verify(document, fields, approved_digest, label):
    need(keys(document, fields) and is_digest(approved_digest)
         and hmac.compare_digest(fingerprint(document), approved_digest), label + "_unverified")
    need(document["version"] == VERSION, "unsupported_version")


def reference(suite, pin):
    verify(suite, SUITE, pin, "reference")
    need(matches(suite["id"]) and is_digest(suite["rubric_sha256"])
         and isinstance(suite["cases"], list) and 0 < len(suite["cases"]) <= 1000, "invalid_reference")
    expected = {}
    for case in suite["cases"]:
        need(keys(case, CASE) and matches(case["id"]) and case["id"] not in expected
             and type(case["expected"]) is bool, "invalid_reference_case")
        expected[case["id"]] = case["expected"]
    return expected


def observations(run, pin, suite_pin, expected):
    verify(run, RUN, pin, "run")
    need(run["suite_sha256"] == suite_pin and matches(run["source_commit"], COMMIT), "run_scope_mismatch")
    need(matches(run["provider"]) and matches(run["model"])
         and run["origin"] in ("chatgpt", "api", "fixture")
         and run["dispatch"] in ("operator_replay", "automated", "fixture")
         and (run["origin"] == "fixture") == (run["dispatch"] == "fixture"), "invalid_route_or_mode")
    cost, cost_proof = run["api_cost_usd_micros"], run["cost_evidence_sha256"]
    need((cost is None and cost_proof is None)
         or (type(cost) is int and 0 <= cost <= 10**12 and is_digest(cost_proof)
             and (run["origin"] == "api" or cost == 0)), "unverified_cost")
    need(isinstance(run["observations"], list) and len(run["observations"]) <= len(expected), "invalid_run_cases")
    seen = {}
    for row in run["observations"]:
        need(keys(row, OBS) and matches(row["id"]) and row["id"] in expected and row["id"] not in seen
             and (row["predicted"] is None or type(row["predicted"]) is bool)
             and type(row["attempts"]) is int and 1 <= row["attempts"] <= 1000
             and is_digest(row["evidence_sha256"]), "invalid_run_case")
        seen[row["id"]] = row
    return seen


def rate(count, total):
    return {"count": count, "total": total, "rate": round(count / total, 6) if total else None}


def regression(expected, current, prior):
    matched, worse, improved, reliability_worse, missing = [], [], [], [], []
    for ident, truth in expected.items():
        if ident not in current or ident not in prior:
            missing.append(ident)
            continue
        before, after = prior[ident], current[ident]
        if before["predicted"] is None or after["predicted"] is None:
            missing.append(ident)
        else:
            matched.append(ident)
            if before["predicted"] is truth and after["predicted"] is not truth:
                worse.append(ident)
            if before["predicted"] is not truth and after["predicted"] is truth:
                improved.append(ident)
        if (before["attempts"] == 1 and before["predicted"] is not None
                and (after["attempts"] != 1 or after["predicted"] is None)):
            reliability_worse.append(ident)
    return {"status": "compared" if not missing else "partial", "paired_cases": matched,
            "correctness_regressions": worse, "correctness_improvements": improved,
            "first_pass_reliability_regressions": reliability_worse, "missing_pairs": missing}


def evaluate(suite, suite_pin, run, run_pin, baseline=None, baseline_pin=None):
    expected = reference(suite, suite_pin)
    actual = observations(run, run_pin, suite_pin, expected)
    cohort = {k: run[k] for k in ("provider", "model", "origin", "dispatch")}
    predictions = {k: row["predicted"] for k, row in actual.items() if row["predicted"] is not None}
    correct = sum(predicted is expected[k] for k, predicted in predictions.items())
    positives = sum(v is True for v in predictions.values())
    true_positives = sum(v is True and expected[k] is True for k, v in predictions.items())
    first_pass = sum(row["attempts"] == 1 and row["predicted"] is not None for row in actual.values())
    diff = {"status": "baseline_not_supplied"}
    if baseline is not None or baseline_pin is not None:
        prior = observations(baseline, baseline_pin, suite_pin, expected)
        if any(baseline[k] != v for k, v in cohort.items()):
            diff = {"status": "not_comparable", "reason": "provider_model_origin_or_dispatch_changed"}
        else:
            diff = regression(expected, actual, prior)
        diff["baseline_sha256"] = baseline_pin
    cost = run["api_cost_usd_micros"]
    return {
        "status": "evaluation_only",
        "suite_sha256": suite_pin, "run_sha256": run_pin, "source_commit": run["source_commit"], "cohort": cohort,
        "cost": {"api_cost_usd_micros": cost, "api_cost_evidence_sha256": run["cost_evidence_sha256"],
                 "api_status": "recorded" if cost is not None else "unmeasured",
                 "chatgpt_subscription_cost_usd_micros": None},
        "reliability": {"first_attempt_completed": rate(first_pass, len(actual)),
                        "observed_cases": len(actual), "scheduled_cases": len(expected),
                        "failed_to_return_result": [k for k, row in actual.items() if row["predicted"] is None]},
        "precision": rate(true_positives, positives),
        "accuracy": rate(correct, len(predictions)),
        "missing_observations": [k for k in expected if k not in actual],
        "regression": diff,
        "routing_authorized": False, "promotion_authorized": False, "release_authorized": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("--suite-digest", required=True)
    parser.add_argument("--run-digest", required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--baseline-digest")
    args = parser.parse_args(argv)
    try:
        report = evaluate(load_packet(args.suite), args.suite_digest, load_packet(args.run), args.run_digest,
                          load_packet(args.baseline) if args.baseline else None, args.baseline_digest)
    except EvaluationBlocked as exc:
        print(json.dumps({"status": "evaluation_blocked", "reason": str(exc), "release_authorized": False}))
        return 1
    except (OSError, ValueError, TypeError, RecursionError):
        print(json.dumps({"status": "evaluation_blocked", "reason": "missing_or_unreadable_evidence",
                          "release_authorized": False}))
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
