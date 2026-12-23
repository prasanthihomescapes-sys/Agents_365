"""Bind self-reported operator observations to an exact local pilot packet."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
import re
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as CompressionError

from .campaign_resume import resume_review
from .recipes.campaign_evidence import digest
from .recipes.campaign_review_decision import bounded_line
from .recipes.campaign_team import render_report

MAX_PILOT = 512 * 1024
FILES = {"README.md": 16 * 1024, "campaign-agent.zip": 64 * 1024, "campaign-source.csv": 32 * 1024,
         "campaign-brief.json": 64 * 1024, "campaign-review-session.json": 256 * 1024,
         "review-sha256.txt": 65, "campaign-feedback.json": 16 * 1024, "acceptance.json": 32 * 1024}
CHECKS = {
    "scoped_build": "Built the scoped agent without editing files.",
    "citations": "Saw all four cited sections from the CSV.",
    "fresh_session": "Reopened the exact brief in a fresh session without rebuilding.",
    "feedback": "Downloaded feedback tied to the draft, with no release approval.",
    "wrong_digest": "Wrong digest refused and earlier draft or receipt no longer shown.",
}
OUTCOMES = ("Not observed", "Passed", "Failed")


@dataclass(frozen=True)
class PilotEvidence:
    commit: str
    packet_sha256: str
    acceptance_sha256: str
    review_sha256: str
    scope: tuple[str, str]


def pin(data):
    return sha256(data).hexdigest()


def json_object(data):
    def pairs(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("Duplicate pilot JSON key.")
        return result

    result = json.loads(data.decode("utf-8"), object_pairs_hook=pairs)
    if type(result) is not dict:
        raise ValueError("Expected pilot JSON object.")
    return result


def verify_pilot(raw, expected_sha256):
    if (type(raw) is not bytes or not 0 < len(raw) <= MAX_PILOT or type(expected_sha256) is not str
            or not re.fullmatch("[a-f0-9]{64}", expected_sha256) or pin(raw) != expected_sha256):
        raise ValueError("Pilot ZIP does not match the separately retained digest.")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) != len(FILES) or {e.filename for e in entries} != set(FILES):
                raise ValueError("Unexpected pilot ZIP entries.")
            contents = {}
            for e in entries:
                limit = FILES[e.filename]
                if (not 0 < e.file_size <= limit or e.flag_bits & 1
                        or e.compress_type not in (ZIP_DEFLATED, ZIP_STORED)):
                    raise ValueError("Unsupported pilot ZIP entry.")
                with archive.open(e) as member:
                    body = member.read(limit + 1)
                if len(body) != e.file_size or len(body) > limit:
                    raise ValueError("Pilot ZIP entry exceeded its limit.")
                contents[e.filename] = body
    except (BadZipFile, CompressionError, EOFError, NotImplementedError, RuntimeError) as exc:
        raise ValueError("Invalid pilot ZIP.") from exc

    proof = json_object(contents["acceptance.json"])
    commit = proof.get("source_commit")
    reviewed = proof.get("review_sha256")
    if (proof.get("version") != "studio-local-operator-pilot@1"
            or proof.get("status") != "scripted_pilot_passed"
            or proof.get("manual_operator_verified") is not False
            or proof.get("execution_authorized") is not False or proof.get("release_authorized") is not False
            or type(commit) is not str or not re.fullmatch("[a-f0-9]{40}", commit)
            or proof.get("files") != {name: pin(body) for name, body in contents.items()
                                      if name != "acceptance.json"}
            or type(reviewed) is not str
            or contents["review-sha256.txt"] != (reviewed + "\n").encode()):
        raise ValueError("Invalid automated pilot evidence.")
    item = resume_review(contents["campaign-review-session.json"], reviewed)
    receipt = json_object(contents["campaign-feedback.json"])
    if (item.source_format != "csv" or item.source != contents["campaign-source.csv"]
            or render_report(item.report) != contents["campaign-brief.json"]
            or item.report["scope"] != proof.get("scope")
            or pin(contents["campaign-brief.json"]) != proof.get("report_sha256")
            or receipt.get("input_sha256") != pin(item.source) or receipt.get("report_sha256") != proof.get("report_sha256")
            or receipt.get("release_authorized") is not False or receipt.get("execution_authorized") is not False
            or receipt.get("feedback_sha256") != proof.get("feedback_receipt_sha256")
            or digest({key: value for key, value in receipt.items() if key != "feedback_sha256"})
            != proof.get("feedback_receipt_sha256")):
        raise ValueError("Pilot draft, source, and receipt do not match.")
    scope = item.report["scope"]
    return PilotEvidence(commit, expected_sha256, pin(contents["acceptance.json"]), reviewed,
                         (scope["tenant"], scope["campaign"]))


def record_observation(evidence, *, operator, outcomes, elapsed_seconds, file_edits, note, attested):
    operator = bounded_line(operator, 100)
    if attested is not True:
        raise ValueError("The operator must attest these are their own observations.")
    if (type(outcomes) is not dict or set(outcomes) != set(CHECKS)
            or any(value not in OUTCOMES for value in outcomes.values())
            or type(elapsed_seconds) is not int or not 1 <= elapsed_seconds <= 86400
            or type(file_edits) is not int or not 0 <= file_edits <= 100):
        raise ValueError("Invalid observations, elapsed time, or file-edit count.")
    note = bounded_line(note, 500) if note else ""
    failed = [key for key in CHECKS if outcomes[key] == "Failed"]
    missing = [key for key in CHECKS if outcomes[key] == "Not observed"]
    if (failed or file_edits) and not note:
        raise ValueError("Describe the blocker or required edits.")
    status = ("operator_reported_fail" if failed or file_edits else
              "operator_reported_incomplete" if missing else "operator_reported_pass")
    entry = {"version": "studio-operator-observation@1", "status": status, "source_commit": evidence.commit,
             "pilot_bundle_sha256": evidence.packet_sha256,
             "pilot_acceptance_sha256": evidence.acceptance_sha256, "pilot_review_sha256": evidence.review_sha256,
             "scope": dict(zip(("tenant", "campaign"), evidence.scope)), "operator": operator,
             "operator_identity": "self_declared_not_verified", "operator_attested": True,
             "independent_operator_verification": False, "outcomes": dict(outcomes),
             "elapsed_seconds": elapsed_seconds, "file_edits": file_edits, "note": note,
             "failed": failed, "not_observed": missing, "execution_authorized": False, "release_authorized": False}
    return {**entry, "observation_sha256": digest(entry)}
