"""Record unsigned local feedback for an exact, reproducible campaign draft."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from .campaign_team import read, render_report, run
    from .campaign_evidence import digest, parse
else:
    from agent import read, render_report, run
    from campaign_evidence import digest, parse

VERSION = "campaign-review-decision@1"
MAX_REPORT = 64 * 1024


def bounded_line(value, limit):
    if (type(value) is not str or not 0 < len(value) <= limit
            or value != value.strip() or not value.isprintable()):
        raise ValueError("Invalid reviewer name or reason.")
    return value


def record(contract, source, report, pin, reviewer, decision, reason, *, source_format="json"):
    reviewer, reason = bounded_line(reviewer, 100), bounded_line(reason, 500)
    if decision not in ("acknowledge", "request_changes"):
        raise ValueError("Unsupported feedback decision.")
    if type(report) is not bytes or not 0 < len(report) <= MAX_REPORT or sha256(report).hexdigest() != pin:
        raise ValueError("Report does not match the retained digest.")
    expected = run(parse(contract), source, source_format=source_format)
    if report != render_report(expected):
        raise ValueError("Report does not reproduce from this input and contract.")
    if expected["status"] != "ready_for_human_review" or expected["draft"] is None:
        raise ValueError("No reviewable draft.")
    entry = {
        "version": VERSION, "status": "feedback_recorded", "scope": expected["scope"],
        "contract_file_sha256": sha256(contract).hexdigest(),
        "contract_sha256": expected["contract_sha256"], "input_sha256": expected["input_sha256"],
        "source_adapter": expected["source_adapter"], "report_sha256": pin,
        "draft_sha256": digest(expected["draft"]),
        "workflow_receipt_sha256": expected["role_receipts"][-1]["receipt_sha256"],
        "reviewer": reviewer, "decision": decision, "reason": reason,
        "reviewer_identity": "self_declared_not_verified", "human_review_required": True,
        "execution_authorized": False, "release_authorized": False,
    }
    return {**entry, "feedback_sha256": digest(entry)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--source-format", choices=("json", "csv"), default="json")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--report-sha256", required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--decision", choices=("acknowledge", "request_changes"), required=True)
    parser.add_argument("--reason", required=True)
    args = parser.parse_args()
    try:
        with args.report.open("rb") as stream:
            report = stream.read(MAX_REPORT + 1)
        receipt = record(read(Path(__file__).with_name("contract.json")), read(args.input), report,
                         args.report_sha256, args.reviewer, args.decision, args.reason,
                         source_format=args.source_format)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        print(json.dumps({"status": "feedback_not_recorded", "execution_authorized": False,
                          "release_authorized": False}, sort_keys=True))
        return 2
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
