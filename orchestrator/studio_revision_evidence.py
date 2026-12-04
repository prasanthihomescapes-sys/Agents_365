"""Read-only, redacted linkage between two staged Studio review cycles."""
import argparse
import hmac
import json
from pathlib import Path
import sys

from core import fingerprint
from studio_packet_verify import is_digest, keys, load_packet, require
from studio_review_feedback import target

VERSION = "studio-revision-evidence-v1"
BINDING = {"job_id", "packet_sha256", "work_order_sha256", "receipt_sha256", "candidate_sha256"}
CYCLE = BINDING | {"contract_sha256", "patch_sha256"}
LINEAGE = BINDING | {"feedback_sha256", "draft_sha256"}
FIELDS = {"version", "source", "revision", "lineage", "execution_authorized", "release_authorized"}


def witness(ready, record, packet):
    """Recheck the staged patch; retain references only, never paths or content."""
    binding = target(ready, record, packet)
    return {"job_id": packet["job_id"], **binding,
            **{key: record["receipt"][key] for key in ("contract_sha256", "patch_sha256")}}


def build_report(source, ready, record, packet):
    """Create a review snapshot, not an executable or an approval envelope."""
    require(source is not None, "Source cycle witness is missing from this session.")
    revision = witness(ready, record, packet)
    report = {"version": VERSION, "source": source, "revision": revision,
              "lineage": packet["request"].get("revision_source"),
              "execution_authorized": False, "release_authorized": False}
    digest = fingerprint(report)
    verify_report(report, digest)
    return report, digest


def verify_report(report, expected_digest):
    """Check linkage, then compare with a digest obtained separately from the export."""
    require(is_digest(expected_digest), "A separately retained SHA-256 is required.")
    require(keys(report, FIELDS) and report["version"] == VERSION
            and report["execution_authorized"] is False and report["release_authorized"] is False,
            "Invalid or authorizing revision evidence.")
    for key in ("source", "revision", "lineage"):
        section = report[key]
        require(keys(section, LINEAGE if key == "lineage" else CYCLE)
                and all(is_digest(value) for value in section.values()),
                "Missing or malformed revision evidence.")
    source, revision, lineage = (report[key] for key in ("source", "revision", "lineage"))
    require(all(source[key] == lineage[key] for key in BINDING),
            "Revision lineage does not match the source cycle.")
    require(all(source[key] != revision[key] for key in ("job_id", "packet_sha256", "work_order_sha256",
                                                         "receipt_sha256", "contract_sha256")),
            "Revision cycle reuses the source review or approval.")
    require(hmac.compare_digest(fingerprint(report), expected_digest), "Revision evidence digest does not match.")
    return {"status": "anchored_linkage_verified", "evidence_sha256": expected_digest,
            "source_job_id": source["job_id"], "revision_job_id": revision["job_id"],
            "patch_rechecked": False, "execution_authorized": False, "release_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--expected-digest", required=True)
    args = parser.parse_args(argv)
    try:
        require(args.report.is_file(), "Revision evidence file is missing.")
        result = verify_report(load_packet(args.report), args.expected_digest)
    except (OSError, ValueError, RecursionError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError) else "Evidence unavailable."
        print(f"Revision evidence rejected: {reason}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
