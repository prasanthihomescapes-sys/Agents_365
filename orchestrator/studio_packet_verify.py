"""Offline verifier for versioned Engineering Studio review packets."""
import argparse
import hmac
import json
import re
import sys
from pathlib import Path

from jsonschema import ValidationError, validate

from coding_pilot import ISSUE, ROLES as FIXTURE_ROLES, SOURCE_HASH, verify_draft
from core import encode, fingerprint
from engineering_roles import CATALOG, FIXTURE, GATES, OUTPUT, ROLE_SETS, grade, intake_schema, outputs

MAX_BYTES = 256 * 1024
HEX = re.compile(r"[0-9a-f]{64}")
PACKET_KEYS = {
    "job_id", "status", "request", "roles", "fixture", "fixture_digest",
    "release_authorized", "approval_gates",
}
EVIDENCE_KEYS = {
    "task", "attempt", "role", "contract", "rule_version", "plan_digest", "grade_digest",
    "input_digest", "output_digest", "prior_receipts", "result",
}
FIXTURE_KEYS = {
    "status", "issue", "source_sha256", "patch", "patch_sha256", "checks", "receipts",
}


class InvalidPacket(ValueError):
    """A verification error suitable for an operator-facing report."""


def require(condition, message):
    if not condition:
        raise InvalidPacket(message)


def keys(value, expected):
    return isinstance(value, dict) and set(value) == expected


def is_digest(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def object_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate JSON field.")
        result[key] = value
    return result


def reject_constant(_value):
    raise InvalidPacket("Non-finite JSON number.")


def load_packet(path):
    with Path(path).open("rb") as source:
        raw = source.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, "Packet exceeds size limit.")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs,
                          parse_constant=reject_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise InvalidPacket("Invalid JSON packet.") from None


def schema_valid(value, schema):
    try:
        validate(value, schema)
    except ValidationError:
        raise InvalidPacket("Packet data violates its contract.") from None


def check_fixture(fixture):
    require(keys(fixture, FIXTURE_KEYS), "Invalid fixture evidence.")
    require(fixture["status"] == "ready_for_owner_review"
            and fixture["source_sha256"] == SOURCE_HASH
            and fixture["issue"] == ISSUE
            and isinstance(fixture["patch"], str) and len(fixture["patch"]) <= 1000
            and is_digest(fixture["patch_sha256"])
            and keys(fixture["receipts"], set(FIXTURE_ROLES))
            and all(map(is_digest, fixture["receipts"].values())), "Invalid fixture provenance.")
    try:
        check = verify_draft({"patch": fixture["patch"], "patch_sha256": fixture["patch_sha256"]})
    except (TypeError, ValueError, SyntaxError):
        raise InvalidPacket("Fixture patch verification failed.") from None
    require(encode(fixture["checks"]) == encode(check["cases"]), "Fixture test observations do not match patch.")
    return fingerprint(fixture)


def verify_packet(packet, expected_digest=None):
    require(keys(packet, PACKET_KEYS), "Invalid packet envelope.")
    require(packet["release_authorized"] is False and packet["approval_gates"] == list(GATES),
            "Packet claims unauthorized release authority.")
    sample = packet["fixture"] is not None
    if sample:
        require(packet["request"] == FIXTURE, "Fixture cannot authorize a custom brief.")
        fixture_digest = check_fixture(packet["fixture"])
    else:
        fixture_digest = None
    expected_state = "fixture_ready_for_owner_review" if sample else "planning_ready_for_owner_review"
    require(packet["status"] == expected_state and packet["fixture_digest"] == fixture_digest,
            "Packet state or fixture digest does not match evidence.")
    roles = packet["roles"]
    require(isinstance(roles, list) and roles and isinstance(roles[0], dict)
            and isinstance(roles[0].get("evidence"), dict), "Invalid role envelope.")
    version = roles[0]["evidence"].get("rule_version")
    require(isinstance(version, str) and version in ROLE_SETS, "Unknown role roster.")
    schema_valid(packet["request"], intake_schema(version))
    roster = ROLE_SETS[version]
    require(len(roles) == len(roster), "Unexpected role count.")
    job = fingerprint([version, packet["request"], sample])
    require(packet["job_id"] == job, "Job digest does not match intake.")
    prior, task_ids = [], set()
    first_fixture_role = roster.index("build")
    for index, (role, row) in enumerate(zip(roster, roles)):
        require(keys(row, {"name", "receipt_sha256", "evidence"})
                and row["name"] == CATALOG[role], "Unexpected role order.")
        ev = row["evidence"]
        require(keys(ev, EVIDENCE_KEYS), "Invalid receipt envelope.")
        require(type(ev["task"]) is int and ev["task"] > 0 and ev["task"] not in task_ids
                and type(ev["attempt"]) is int and 1 <= ev["attempt"] <= 2
                and ev["role"] == role and ev["contract"] == f"studio.{role}@1"
                and ev["rule_version"] == version and ev["prior_receipts"] == prior
                and is_digest(ev["plan_digest"]) and is_digest(ev["grade_digest"]),
                "Receipt metadata or lineage is invalid.")
        task_ids.add(ev["task"])
        payload = {
            "job": job, "request": packet["request"], "sample": sample,
            "fixture_digest": fixture_digest if index >= first_fixture_role else None,
            "previous": prior.copy(),
        }
        result = ev["result"]
        schema_valid(result, OUTPUT)
        require(ev["input_digest"] == fingerprint(payload) and ev["output_digest"] == fingerprint(result)
                and grade(role, payload, result)["passed"] and result == outputs(role, payload, version),
                "Role artifact does not match the verified intake and context.")
        digest = fingerprint(ev)
        require(row["receipt_sha256"] == digest, "Role receipt digest does not match.")
        prior.append(digest)

    digest = fingerprint(packet)
    if expected_digest is not None:
        require(is_digest(expected_digest), "Invalid expected SHA-256.")
        require(hmac.compare_digest(digest, expected_digest), "Trusted packet digest does not match.")
    return {
        "status": "anchored_integrity_verified" if expected_digest else "internal_consistency_verified",
        "packet_sha256": digest, "roles_verified": len(roles), "fixture_verified": sample,
        "release_authorized": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("--expected-digest", help="Canonical SHA-256 retained through a trusted channel")
    args = parser.parse_args(argv)
    try:
        result = verify_packet(load_packet(args.packet), args.expected_digest)
    except InvalidPacket as exc:
        print(f"Rejected: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("Rejected: packet could not be read.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
