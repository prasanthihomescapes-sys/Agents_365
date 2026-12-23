"""Application-scoped release assessment; never dispatches agents or deploys."""
import hmac
import re

from core import fingerprint
from studio_packet_verify import is_digest

VERSION = "studio-application-v1"
MAX_TTL = 86400
REVIEW = {
    "architecture": "studio-planner",
    "coordination": "studio-builder-controller",
    "control": "studio-bound-review",
    "governance": "studio-policy-controller",
    "application_evals": "isolated-dogfood-runner",
    "observability": "local-audit-ledger",
    "governed_learning": "offline-studio-suite",
}
LIVE = {
    "production_access": "production-identity-authority",
    "data_isolation": "independent-data-reviewer",
    "live_application_acceptance": "application-acceptance-owner",
    "spend_limits": "production-budget-owner",
    "live_observability": "production-operations",
    "rollback_rehearsal": "production-operations",
    "independent_release_review": "independent-release-reviewer",
    "owner_release_approval": "human-release-owner",
}
ALL_GATES = {**REVIEW, **LIVE}
ROLES = ("requirements", "architect", "builder", "independent_verifier", "operations", "release_owner")
EFFECTS = ["draft", "verify_in_isolation", "record_redacted_evidence"]
REQUIRED_SIGNALS = {"audit_receipt", "blocked_or_missing_evidence", "retry_or_replay"}
KEY = re.compile(r"[a-z][a-z0-9_]{1,60}")
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
OID = re.compile(r"[0-9a-f]{40}")


class ApplicationBlocked(ValueError):
    def __init__(self, reason, missing=()):
        super().__init__(reason)
        self.reason = reason
        self.missing_evidence = tuple(missing)

    def outcome(self):
        return {"status": "application_assessment_blocked", "reason": self.reason,
                "missing_evidence": list(self.missing_evidence), "authorized": False,
                "release_authorized": False, "deployment_performed": False}


def need(value, code, missing=()):
    if not value:
        raise ApplicationBlocked(code, missing)


def keys(value, *expected):
    return isinstance(value, dict) and set(value) == set(expected)


def identifier(value):
    return isinstance(value, str) and KEY.fullmatch(value) is not None


def names(values, minimum=1):
    return (isinstance(values, list) and minimum <= len(values) <= 40
            and all(identifier(x) for x in values) and len(values) == len(set(values)))


def fields_match(value, expected):
    return isinstance(value, str) and expected.fullmatch(value) is not None


def valid_handoffs(roles, handoffs):
    if not (isinstance(roles, dict) and set(ROLES) <= set(roles) and len(roles) <= 16
            and all(identifier(k) and identifier(v) for k, v in roles.items())
            and len(set(roles.values())) == len(roles) and isinstance(handoffs, list)
            and 5 <= len(handoffs) <= 40):
        return False
    paths = {role: set() for role in roles}
    for edge in handoffs:
        if not (isinstance(edge, list) and len(edge) == 2 and all(identifier(x) and x in roles for x in edge)):
            return False
        start, end = edge
        if end in paths[start]:
            return False
        paths[start].add(end)

    def reachable(start, skip=None):
        seen, remaining = set(), list(paths[start])
        while remaining:
            node = remaining.pop()
            if node != skip and node not in seen:
                seen.add(node)
                remaining.extend(paths[node])
        return seen

    all_reachable = {role: reachable(role) for role in roles}
    start, finish = ROLES[0], ROLES[-1]
    if (any(role in travel for role, travel in all_reachable.items())
            or all_reachable[start] != set(roles) - {start}
            or any(finish not in travel for role, travel in all_reachable.items() if role != finish)
            or any(right not in all_reachable[left] for left, right in zip(ROLES, ROLES[1:]))):
        return False
    # Every valid path must pass each core role; adding an application specialist cannot bypass one.
    return all(finish not in reachable(start, skip=role) for role in ROLES[1:-1])


def verify_contract(contract, contract_pin):
    missing = [k for k, v in (("application_contract", contract), ("application_contract_pin", contract_pin)) if v is None]
    need(not missing, "missing_application_contract", missing)
    need(keys(contract, "version", "application", "repository", "business_outcome", "roles",
              "handoffs", "review_effects", "acceptance_cases", "signals", "learning_mode"),
         "invalid_application_contract")
    need(contract["version"] == VERSION and identifier(contract["application"])
         and fields_match(contract["repository"], REPO)
         and isinstance(contract["business_outcome"], str) and 1 <= len(contract["business_outcome"]) <= 300
         and contract["business_outcome"].isprintable(), "invalid_application_identity")
    roles = contract["roles"]
    need(valid_handoffs(roles, contract["handoffs"]), "invalid_or_conflicting_role_handoffs")
    need(contract["review_effects"] == EFFECTS and contract["learning_mode"] == "human_gated_evidence_only",
         "application_effects_or_learning_not_allowed")
    need(names(contract["acceptance_cases"], 3) and names(contract["signals"])
         and REQUIRED_SIGNALS <= set(contract["signals"]), "missing_application_cases_or_signals")
    need(is_digest(contract_pin) and hmac.compare_digest(fingerprint(contract), contract_pin),
         "application_contract_provenance_unverified")


def receipt_check(contract, contract_pin, commit, gate, row, pin, now):
    expected_source = ALL_GATES[gate]
    check = {"gate": gate, "required_source": expected_source, "passed": False,
             "reason": "missing_evidence", "missing_evidence": []}
    if row is None or pin is None:
        check["missing_evidence"] = (["evidence_receipt"] if row is None else []) + (
            ["independently_retained_receipt_pin"] if pin is None else [])
        return check
    if (not keys(row, "version", "application", "contract_sha256", "commit", "gate", "issuer", "mode",
                 "artifact_sha256", "issued_at", "expires_at", "passed", "case_ids")
            or type(row["passed"]) is not bool or not is_digest(row["artifact_sha256"])
            or type(row["issued_at"]) is not int or type(row["expires_at"]) is not int):
        check["reason"] = "invalid_evidence"
    elif (row["version"], row["application"], row["contract_sha256"], row["commit"], row["gate"]) != (
            VERSION, contract["application"], contract_pin, commit, gate):
        check["reason"] = "evidence_scope_mismatch"
    elif (row["issuer"], row["mode"]) != (expected_source, "isolated_review" if gate in REVIEW else "production"):
        check["reason"] = "wrong_evidence_source_or_mode"
    elif (row["case_ids"] != (contract["acceptance_cases"] if gate in (
            "application_evals", "live_application_acceptance") else [])):
        check["reason"] = "application_acceptance_cases_mismatch"
    elif not 0 < row["expires_at"] - row["issued_at"] <= MAX_TTL or not row["issued_at"] <= now < row["expires_at"]:
        check["reason"] = "evidence_not_current"
    elif not is_digest(pin) or not hmac.compare_digest(fingerprint(row), pin):
        check["reason"] = "receipt_provenance_unverified"
    else:
        check.update(passed=row["passed"], reason="passed" if row["passed"] else "required_gate_failed",
                     verified_source=expected_source, artifact_sha256=row["artifact_sha256"])
    return check


def assess(contract, contract_pin, commit, receipts, trusted_pins, *, now):
    """Pins come from the trusted control plane, not from requester attestations."""
    verify_contract(contract, contract_pin)
    need(fields_match(commit, OID), "missing_or_invalid_candidate_commit",
         ("candidate_commit",) if commit is None else ())
    need(type(now) is int and 0 <= now < 10**12, "invalid_assessment_clock")
    need(isinstance(receipts, dict) and isinstance(trusted_pins, dict)
         and set(receipts) <= set(ALL_GATES) and set(trusted_pins) <= set(ALL_GATES), "invalid_evidence_set")
    checks = [receipt_check(contract, contract_pin, commit, gate, receipts.get(gate),
                            trusted_pins.get(gate), now) for gate in ALL_GATES]
    review_blockers = [item["gate"] for item in checks if item["gate"] in REVIEW and not item["passed"]]
    production_blockers = [item["gate"] for item in checks if not item["passed"]]
    return {
        "version": VERSION, "application": contract["application"], "contract_sha256": contract_pin,
        "commit": commit, "status": "review_blocked" if review_blockers else "review_ready",
        "production_status": "blocked" if production_blockers else "ready_for_external_release_decision",
        "review_blockers": review_blockers, "production_blockers": production_blockers, "checks": checks,
        "authorized": False, "release_authorized": False, "deployment_performed": False,
    }
