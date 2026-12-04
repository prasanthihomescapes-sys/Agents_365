"""Read-only view of the exact staged candidate tied to the real Studio review."""
import hashlib
import hmac
import json
from pathlib import Path

from core import fingerprint
from studio_builder_handoff import bounded_git
from studio_packet_verify import is_digest, keys, object_pairs, reject_constant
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
    order, receipt = rec["work_order"], rec["receipt"]
    require(isinstance(order, dict) and order.get("job_id") == handoff["job_id"]
            and order.get("packet_sha256") == handoff["evidence"]["review_packet_sha256"],
            "Candidate belongs to another review.")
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
