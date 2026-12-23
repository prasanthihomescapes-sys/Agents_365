"""Read an operator-pinned acceptance record without running tests or granting authority."""
import hashlib
import hmac
import json
import re
from pathlib import Path

from studio_packet_verify import is_digest, keys, object_pairs, reject_constant

MAX_BYTES = 16 * 1024
VERSION = "studio-acceptance-v1"
STAGED_VERSION = "studio-staged-acceptance-v1"
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
COMMIT = re.compile(r"[0-9a-f]{40}")
CHECK = re.compile(r"[A-Za-z0-9_.:-]{1,180}")


def read_acceptance(path, expected_digest, handoff, *, staged=None):
    """The pin comes from the local operator, never from the record or browser."""
    if not is_digest(expected_digest) or handoff["mode"] != "draft_project_plan":
        raise ValueError("No trusted acceptance evidence for this review.")
    source_path = Path(path)
    if not source_path.is_file():
        raise ValueError("Acceptance evidence file is unavailable.")
    with source_path.open("rb") as source:
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), expected_digest):
        raise ValueError("Acceptance evidence does not match its operator pin.")
    try:
        report = json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs,
                            parse_constant=reject_constant)
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError("Invalid acceptance evidence document.") from None
    fields = {"version", "review_packet_sha256", "repository", "candidate_commit", "source", "results"}
    if staged is not None:
        fields.add("staged_qa")
    if (not keys(report, fields)
            or report["version"] != (VERSION if staged is None else STAGED_VERSION)
            or report["review_packet_sha256"] != handoff["evidence"]["review_packet_sha256"]
            or not matches(REPOSITORY, report["repository"])
            or not matches(COMMIT, report["candidate_commit"])):
        raise ValueError("Acceptance evidence does not match this review packet.")
    if staged is not None and (report["staged_qa"] != staged or report["repository"] != staged["repository"]):
        raise ValueError("Acceptance evidence is for a different staged candidate or QA run.")
    source = report["source"]
    if (not keys(source, {"run_id", "run_attempt", "job_id", "job_log_sha256"})
            or not all(type(source[k]) is int and 0 < source[k] < 10**20
                       for k in ("run_id", "run_attempt", "job_id"))
            or not is_digest(source["job_log_sha256"])):
        raise ValueError("Acceptance evidence has no exact CI source.")
    labels = handoff["acceptance_checklist"]
    from core import fingerprint

    known = {item["id"]: item for item in labels}
    row_keys = {"id", "outcome", "check"}
    if staged is not None:
        row_keys.add("requirement_sha256")
    outcomes = report["results"]
    if not isinstance(outcomes, list) or not 0 < len(outcomes) <= len(known):
        raise ValueError("Acceptance evidence must contain one or more observed outcomes.")
    by_id = {}
    for row in outcomes:
        if (not keys(row, row_keys)
                or not isinstance(row["id"], str) or row["id"] not in known
                or row["id"] in by_id or row["outcome"] not in ("passed", "failed")
                or not matches(CHECK, row["check"])):
            raise ValueError("Acceptance evidence has an invalid or duplicate check.")
        if staged is not None and row["requirement_sha256"] != fingerprint(known[row["id"]]["requirement"]):
            raise ValueError("Acceptance criterion evidence does not match the approved requirement.")
        by_id[row["id"]] = row
    source_url = (f'https://github.com/{report["repository"]}/actions/runs/'
                  f'{source["run_id"]}/job/{source["job_id"]}')
    return {
        "review_packet_sha256": report["review_packet_sha256"],
        "record_sha256": expected_digest,
        "repository": report["repository"],
        "candidate_commit": report["candidate_commit"],
        "source_url": source_url,
        "run_attempt": source["run_attempt"],
        "job_log_sha256": source["job_log_sha256"],
        "outcomes": [by_id.get(item["id"], {"id": item["id"], "outcome": "missing", "check": None})
                     for item in labels],
    }


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None
