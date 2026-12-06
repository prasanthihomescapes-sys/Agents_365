"""Record local reviewer feedback for one pinned, reproducible release review."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from .release_review import render_report, review
    from .release_notes import line, parse, read
else:
    from agent import render_report, review
    from release_notes import line, parse, read

VERSION = "release-review-decision@1"


def bounded_report(path):
    if not path.is_file():
        raise ValueError("Expected a regular report file.")
    with path.open("rb") as stream:
        return stream.read(512 * 1024 + 1)


def record(contract_bytes, source_bytes, report_bytes, report_pin, reviewer, decision, reason):
    reviewer, reason = line(reviewer, 100), line(reason, 500)
    digest = sha256(report_bytes).hexdigest()
    if report_pin != digest:
        raise ValueError("Report does not match the reviewer-supplied digest.")
    report = review(parse(contract_bytes), source_bytes)
    expected = render_report(report)
    if report_bytes not in (expected, expected.replace(b"\n", b"\r\n")):
        raise ValueError("Report cannot be reproduced from this contract and input.")
    if decision not in ("acknowledge", "request_changes"):
        raise ValueError("Unsupported decision.")
    if decision == "acknowledge" and report["status"] != "draft_for_human_review":
        raise ValueError("A blocked report can only receive a request for changes.")
    return {
        "version": VERSION, "repository": report["repository"], "commit": report["commit"],
        "contract_sha256": sha256(contract_bytes).hexdigest(), "input_sha256": report["input_sha256"],
        "report_sha256": digest, "report_status": report["status"],
        "decision": decision, "reason": reason, "reviewer": reviewer,
        "reviewer_identity": "self_declared_not_verified", "release_authorized": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--report-sha256", required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--decision", choices=("acknowledge", "request_changes"), required=True)
    parser.add_argument("--reason", required=True)
    args = parser.parse_args()
    try:
        contract = read(Path(__file__).with_name("contract.json"))
        receipt = record(contract, read(args.input), bounded_report(args.report), args.report_sha256,
                         args.reviewer, args.decision, args.reason)
    except (OSError, ValueError, TypeError, RecursionError) as error:
        parser.exit(2, f"Decision not recorded: {error}\n")
    print(json.dumps(receipt, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
