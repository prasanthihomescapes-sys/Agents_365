"""Read-only view of the exact staged candidate tied to the real Studio review."""
import argparse
import hashlib
import hmac
import json
import sys
from pathlib import Path

from core import fingerprint
from studio_builder_handoff import bounded_git
from studio_packet_verify import is_digest, keys, load_packet, object_pairs, reject_constant
from studio_work_order import check

VERSION = "studio-candidate-preview-v1"
MAX_RECORD = 32 * 1024
MAX_PREVIEW = 64 * 1024
MAX_SOURCE = 512 * 1024
FIELDS = {"version", "work_order", "work_order_sha256", "candidate_path", "receipt", "receipt_sha256"}
RECEIPT = {"status", "contract_sha256", "context_sha256", "patch_sha256", "candidate_sha256",
           "base_commit", "paths", "tests_ran", "release_authorized"}


class CandidateUnavailable(ValueError):
    """Operator-safe rejection of an unverified preview."""


def require(value, message):
    if not value:
        raise CandidateUnavailable(message)


def preview(record_path, expected_digest, packet, handoff):
    """Use a server-local pin, never a browser upload or browser-supplied path."""
    require(is_digest(expected_digest) and handoff["mode"] == "draft_project_plan",
            "No verified preview scope.")
    path = Path(record_path)
    require(path.is_absolute() and path.is_file(), "Candidate record unavailable.")
    with path.open("rb") as source:
        raw = source.read(MAX_RECORD + 1)
    require(0 < len(raw) <= MAX_RECORD and hmac.compare_digest(hashlib.sha256(raw).hexdigest(), expected_digest),
            "Candidate record does not match its pin.")
    try:
        rec = json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs, parse_constant=reject_constant)
    except (UnicodeError, ValueError, RecursionError):
        raise CandidateUnavailable("Invalid candidate record.") from None
    require(keys(rec, FIELDS) and rec["version"] == VERSION, "Unsupported candidate record.")
    order = rec["work_order"]
    require(isinstance(order, dict) and order.get("job_id") == handoff["job_id"]
            and order.get("packet_sha256") == handoff["evidence"]["review_packet_sha256"],
            "Candidate belongs to another review.")
    return inspect_record(rec, packet)


def inspect_record(rec, packet):
    """Revalidate the carried scope and exact staged Git diff."""
    require(keys(rec, FIELDS) and rec["version"] == VERSION, "Unsupported candidate record.")
    order, receipt = rec["work_order"], rec["receipt"]
    require(keys(receipt, RECEIPT) and is_digest(rec["receipt_sha256"])
            and hmac.compare_digest(fingerprint(receipt), rec["receipt_sha256"])
            and receipt["status"] == "local_candidate_ready_for_independent_verification"
            and receipt["tests_ran"] is False and receipt["release_authorized"] is False,
            "Candidate receipt is unverified.")
    require(isinstance(rec["candidate_path"], str) and Path(rec["candidate_path"]).is_absolute(),
            "A local staged checkout is required.")
    repo = Path(rec["candidate_path"]).resolve(strict=True)
    scope = check(repo, packet, order, rec["work_order_sha256"])
    paths = [item["path"] for item in scope["observed"]]
    require(receipt["candidate_sha256"] == scope["candidate_sha256"]
            and receipt["base_commit"] == scope["base_commit"] and receipt["paths"] == paths,
            "The staged candidate changed.")
    total = 0
    for row in scope["observed"]:
        for name in ("before_blob", "after_blob"):
            if row[name] != "0" * 40:
                total += int(bounded_git(repo, "cat-file", "-s", row[name]))
                require(total <= MAX_SOURCE, "Candidate is too large for the workbench preview.")
    patch = bounded_git(repo, "diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-color",
                        "--no-renames", scope["base_commit"], "--", *paths)
    require(0 < len(patch) <= MAX_PREVIEW, "Candidate is too large or missing.")
    require(check(repo, packet, order, rec["work_order_sha256"]) == scope, "The staged candidate changed.")
    return {"base_commit": scope["base_commit"], "candidate_sha256": scope["candidate_sha256"],
            "paths": paths, "patch": patch.decode("utf-8"), "release_authorized": False}



def prepare_record(packet, order_envelope, staged, approved_order, approved_receipt):
    """Produce the same record inspected by the preview; digests are operator inputs."""
    require(is_digest(approved_order) and is_digest(approved_receipt), "Separate review pins are required.")
    require(isinstance(order_envelope, dict) and isinstance(staged, dict)
            and order_envelope.get("work_order_sha256") == approved_order
            and staged.get("receipt_sha256") == approved_receipt, "Input does not match its review pin.")
    record = {"version": VERSION, "work_order": order_envelope["work_order"],
              "work_order_sha256": approved_order, "candidate_path": staged["candidate_path"],
              "receipt": staged["receipt"], "receipt_sha256": approved_receipt}
    inspect_record(record, packet)
    raw = (json.dumps(record, indent=2) + "\n").encode("utf-8")
    require(len(raw) <= MAX_RECORD, "The reviewed record is too large.")
    return raw


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare a verified local Studio candidate review record.")
    parser.add_argument("packet", type=Path)
    parser.add_argument("order", type=Path)
    parser.add_argument("staged", type=Path)
    parser.add_argument("--approved-order-digest", required=True)
    parser.add_argument("--approved-receipt-digest", required=True)
    args = parser.parse_args(argv)
    try:
        inputs = (args.packet, args.order, args.staged)
        require(all(path.is_file() for path in inputs), "Review input file unavailable.")
        packet, order, staged = (load_packet(path) for path in inputs)
        raw = prepare_record(packet, order, staged, args.approved_order_digest, args.approved_receipt_digest)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        print("Candidate review record withheld: missing, changed, expired, or unverified evidence.",
              file=sys.stderr)
        return 1
    sys.stdout.buffer.write(raw)
    print("Candidate record SHA-256: " + hashlib.sha256(raw).hexdigest(), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
