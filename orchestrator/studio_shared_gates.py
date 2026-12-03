"""Deterministic four-layer candidate review gates, in fixture-only shadow mode."""
import argparse
import hmac
import json
import os
import sqlite3
import stat
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from core import encode, fingerprint
from studio_packet_verify import InvalidPacket, is_digest, load_packet

POLICY_VERSION = "studio-shared-gates-v1"
BOUND_POLICY_VERSION = "studio-shared-gates-bound-v2"
OPERATION = "review_candidate"
MAX_EVIDENCE_TTL = 3600
ZERO = "0" * 64
REQUEST_KEYS = {"request_id", "operation", "policy_version", "subject_sha256", "candidate_sha256"}
EVIDENCE_KEYS = {
    "gate_id", "issuer", "mode", "policy_sha256", "subject_sha256", "candidate_sha256",
    "artifact_sha256", "issued_at", "expires_at", "passed",
}


@dataclass(frozen=True)
class Gate:
    name: str
    layer: str
    fixture_issuer: str
    evidence: str


POLICIES = MappingProxyType({
    POLICY_VERSION: (
        Gate("intake_scoped", "input", "fixture-intake-verifier", "validated intake and minimized input"),
        Gate("work_order_scoped", "tool", "fixture-work-order-verifier", "candidate-bound scope and limits"),
        Gate("independent_output_check", "output", "fixture-output-verifier", "independent candidate result"),
        Gate("owner_precedent_bound", "policy", "fixture-policy-owner", "owner-approved policy precedent reference"),
    ),
    BOUND_POLICY_VERSION: (
        Gate("intake_scoped", "input", "packet-verifier", "anchored planning packet"),
        Gate("work_order_scoped", "tool", "work-order-verifier", "candidate-bound staged scope"),
        Gate("independent_output_check", "output", "isolated-runner", "in-process isolated Studio suite result bound to the approved snapshot manifest"),
        Gate("owner_precedent_bound", "policy", "human-policy-authority", "separate human precedent; not activated"),
    ),
})


class GateError(ValueError):
    """Fixed, redaction-safe policy or ledger error."""


def require(condition, message):
    if not condition:
        raise GateError(message)


def policy_document(version=POLICY_VERSION):
    require(isinstance(version, str) and version in POLICIES, "Unknown shared-gate policy version.")
    fixture = version == POLICY_VERSION
    issuer_key = "fixture_issuer" if fixture else "required_issuer"
    return {
        "version": version, "mode": "fixture_shadow_only" if fixture else "bound_review_shadow_only",
        "operation": OPERATION, "gate_combination": "all_required", "max_evidence_ttl": MAX_EVIDENCE_TTL,
        "gates": [{"gate_id": g.name, "layer": g.layer, issuer_key: g.fixture_issuer,
                   "required_evidence": g.evidence} for g in POLICIES[version]],
        "release_authorized": False,
    }


def check_evidence(gate, evidence, request, policy_digest, now):
    result = {"gate_id": gate.name, "layer": gate.layer, "passed": False, "reason": "missing_evidence"}
    if evidence is None:
        return result
    if (set(evidence) != EVIDENCE_KEYS or type(evidence["passed"]) is not bool
            or not is_digest(evidence["artifact_sha256"]) or type(evidence["issued_at"]) is not int
            or type(evidence["expires_at"]) is not int):
        result["reason"] = "invalid_evidence"
    elif evidence["issuer"] != gate.fixture_issuer or evidence["mode"] != "fixture":
        result["reason"] = "wrong_evidence_source"
    elif (evidence["subject_sha256"] != request["subject_sha256"]
          or evidence["candidate_sha256"] != request["candidate_sha256"]
          or evidence["policy_sha256"] != policy_digest):
        result["reason"] = "evidence_scope_mismatch"
    elif (not 0 < evidence["expires_at"] - evidence["issued_at"] <= MAX_EVIDENCE_TTL
          or not evidence["issued_at"] <= now < evidence["expires_at"]):
        result["reason"] = "evidence_not_current"
    else:
        result.update(passed=evidence["passed"], reason="passed" if evidence["passed"] else "required_gate_failed",
                      artifact_sha256=evidence["artifact_sha256"])
    return result


def evaluate_shadow(request, evidence, expected_policy_digest, *, advisory_score=None, now=None):
    """No successful result from this function grants any permission."""
    require(isinstance(request, dict) and is_digest(request.get("request_id")),
            "A redacted request ID is required.")
    policy = request.get("policy_version")
    known_version = isinstance(policy, str) and policy in POLICIES
    version = policy if known_version else None
    request_digests = all(is_digest(request.get(k)) for k in ("subject_sha256", "candidate_sha256"))
    defined_action = request.get("operation") == OPERATION
    result = {
        "request_id": request["request_id"], "mode": "fixture_shadow_only",
        "operation": OPERATION if defined_action else None, "policy_version": version,
        "subject_sha256": request.get("subject_sha256") if request_digests else None,
        "candidate_sha256": request.get("candidate_sha256") if request_digests else None,
        "decision": "denied", "reason": None, "checks": [],
        "advisory_score": advisory_score if type(advisory_score) is int and 0 <= advisory_score <= 100 else None,
        "authorized": False, "release_authorized": False,
    }
    if set(request) != REQUEST_KEYS or not request_digests:
        result["reason"] = "invalid_request"
        return result
    if not defined_action:
        result["reason"] = "operation_not_allowed"
        return result
    if not known_version:
        result["reason"] = "unknown_policy_version"
        return result
    policy_digest = fingerprint(policy_document(version))
    result["policy_sha256"] = policy_digest
    if not is_digest(expected_policy_digest) or not hmac.compare_digest(expected_policy_digest, policy_digest):
        result["reason"] = "policy_digest_not_pinned"
        return result
    if version != POLICY_VERSION:
        result["reason"] = "bound_policy_rejects_caller_evidence"
        return result
    wanted = POLICIES[version]
    known = {g.name for g in wanted}
    if not isinstance(evidence, list) or len(evidence) > len(known):
        result["reason"] = "invalid_evidence_set"
        return result
    indexed = {}
    for row in evidence:
        gate = row.get("gate_id") if isinstance(row, dict) else None
        if not isinstance(gate, str) or gate not in known or gate in indexed:
            result["reason"] = "invalid_evidence_set"
            return result
        indexed[gate] = row

    current = int(time.time()) if now is None else now
    checks = [check_evidence(g, indexed.get(g.name), request, policy_digest, current) for g in wanted]
    result["checks"] = checks
    if all(c["passed"] is True for c in checks):
        result.update(decision="would_pass", reason="all_fixture_gates_passed")
    else:
        result["reason"] = "required_gate_not_met"
    return result


class AuditLedger:
    """Append-only local fixture receipts with stable logical-request replay."""
    def __init__(self, path):
        path = Path(path)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        mode = path.lstat().st_mode
        require(stat.S_ISREG(mode) and not mode & 0o077, "Use a private regular ledger file.")
        self.db = sqlite3.connect(path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS shared_gate_audit (
            seq INTEGER PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
            previous_sha256 TEXT NOT NULL, receipt_sha256 TEXT NOT NULL, recorded_at INTEGER NOT NULL,
            chain_sha256 TEXT NOT NULL, receipt TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS shared_gate_no_update BEFORE UPDATE ON shared_gate_audit
        BEGIN SELECT RAISE(ABORT, 'immutable shared gate audit'); END;
        CREATE TRIGGER IF NOT EXISTS shared_gate_no_delete BEFORE DELETE ON shared_gate_audit
        BEGIN SELECT RAISE(ABORT, 'immutable shared gate audit'); END;
        """)

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _record(self, receipt):
        """Record a receipt only from a trusted evaluator within its transaction."""
        require(self.db.in_transaction, "Audit recording requires a transaction.")
        digest = fingerprint(receipt)
        old = self.db.execute("SELECT * FROM shared_gate_audit WHERE request_id=?",
                              (receipt["request_id"],)).fetchone()
        if old:
            require(old["receipt_sha256"] == digest and old["receipt"] == encode(receipt),
                    "Logical request ID was reused with a different decision; use a new attempt ID.")
            chain, seq, recorded_at = old["chain_sha256"], old["seq"], old["recorded_at"]
        else:
            last = self.db.execute("SELECT seq,chain_sha256 FROM shared_gate_audit ORDER BY seq DESC LIMIT 1").fetchone()
            seq, prev = (last["seq"] + 1, last["chain_sha256"]) if last else (1, ZERO)
            recorded_at = int(time.time())
            chain = fingerprint([seq, prev, digest, recorded_at])
            self.db.execute("INSERT INTO shared_gate_audit VALUES (?,?,?,?,?,?,?)",
                            (seq, receipt["request_id"], prev, digest, recorded_at, chain, encode(receipt)))
        return {"receipt": receipt, "receipt_sha256": digest, "audit_sequence": seq,
                "audit_recorded_at": recorded_at, "audit_chain_sha256": chain}

    def evaluate(self, request, evidence, expected_policy_digest, **kwargs):
        receipt = evaluate_shadow(request, evidence, expected_policy_digest, **kwargs)
        with self.transaction():
            return self._record(receipt)

    def verify(self, expected_tail=None):
        seq, previous = 0, ZERO
        for row in self.db.execute("SELECT * FROM shared_gate_audit ORDER BY seq"):
            seq += 1
            receipt = json.loads(row["receipt"])
            digest = fingerprint(receipt)
            chain = fingerprint([seq, previous, digest, row["recorded_at"]])
            require(row["seq"] == seq and row["previous_sha256"] == previous and row["receipt_sha256"] == digest
                    and row["chain_sha256"] == chain and row["request_id"] == receipt.get("request_id"),
                    "Audit chain does not match recorded decisions.")
            previous = chain
        if expected_tail is not None:
            require(is_digest(expected_tail) and hmac.compare_digest(previous, expected_tail),
                    "Trusted audit tail does not match.")
        return {"status": "audit_chain_matches", "records": seq, "tail_sha256": previous,
                "anchored": expected_tail is not None}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    describe = commands.add_parser("policy")
    describe.add_argument("--version", default=POLICY_VERSION)
    shadow = commands.add_parser("shadow")
    shadow.add_argument("envelope", type=Path)
    shadow.add_argument("--policy-digest", required=True)
    shadow.add_argument("--ledger", type=Path, required=True)
    audit = commands.add_parser("audit")
    audit.add_argument("--ledger", type=Path, required=True)
    audit.add_argument("--expected-tail")
    args = parser.parse_args(argv)
    ledger = None
    try:
        if args.command == "policy":
            policy = policy_document(args.version)
            result = {"policy": policy, "policy_sha256": fingerprint(policy)}
        else:
            ledger = AuditLedger(args.ledger)
            if args.command == "audit":
                result = ledger.verify(args.expected_tail)
            else:
                envelope = load_packet(args.envelope)
                require(isinstance(envelope, dict) and set(envelope) == {"request", "evidence", "advisory_score"},
                        "Invalid shadow request envelope.")
                result = ledger.evaluate(envelope["request"], envelope["evidence"], args.policy_digest,
                                         advisory_score=envelope["advisory_score"])
    except (GateError, InvalidPacket) as exc:
        print(f"Rejected: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, sqlite3.Error, RecursionError):
        print("Rejected: unreadable local gate input or audit store.", file=sys.stderr)
        return 1
    finally:
        if ledger is not None:
            ledger.close()
    print(json.dumps(result, indent=2))
    return 1 if result.get("receipt", {}).get("decision") == "denied" else 0


if __name__ == "__main__":
    raise SystemExit(main())
