"""Three isolated Studio memory layers. Memory records never grant authority."""
import hmac
import json
import math
import sqlite3
from dataclasses import dataclass

from core import fingerprint
from studio_packet_verify import is_digest
from studio_shared_gates import BOUND_POLICY_VERSION, OPERATION, policy_document
from studio_work_order import MAX_TTL

MEMORY_VERSION = "studio-memory-v1"
HISTORY_REUSE_SECONDS = 7 * 86400
KNOWLEDGE_MAX_SECONDS = 90 * 86400
KNOWLEDGE_KEYS = {"version", "scope_sha256", "evidence_sha256", "precedent_sha256", "issued_at", "expires_at"}


class MemoryBlocked(ValueError):
    """A stable, redaction-safe memory denial."""

    def __init__(self, reason, missing=()):
        super().__init__(reason)
        self.reason = reason
        self.missing_evidence = tuple(missing)


def need(condition, code, missing=()):
    if not condition:
        raise MemoryBlocked(code, missing)


def require_digests(**references):
    missing = tuple(sorted(name for name, value in references.items() if value is None))
    need(not missing, "missing_memory_evidence", missing)
    need(all(is_digest(value) for value in references.values()), "invalid_memory_evidence")


def clock(now):
    need(type(now) in (float, int) and 0 <= now < 10**12 and math.isfinite(now),
         "invalid_memory_clock")
    return now


@dataclass(frozen=True)
class AttemptIdentity:
    """The durable reservation identity, plus its exact separately approved capsule."""

    request_id: str
    capsule_sha256: str


class AttemptScratch:
    """One attempt-local snapshot reference, never serialized or reopened."""

    def __init__(self, identity, snapshot_sha256, expires_at, *, now):
        need(type(identity) is AttemptIdentity, "invalid_attempt_identity")
        require_digests(request_id=identity.request_id, capsule_sha256=identity.capsule_sha256,
                        snapshot_sha256=snapshot_sha256)
        now = clock(now)
        need(type(expires_at) is int and 0 < expires_at - now <= MAX_TTL, "scratch_expired")
        self._identity = identity
        self._snapshot = snapshot_sha256
        self._expires_at = expires_at
        self._opened_at = now
        self._state = "open"

    def take(self, identity, *, now):
        need(self._state == "open", "scratch_unavailable")
        need(type(identity) is AttemptIdentity and identity == self._identity, "scratch_scope_mismatch")
        if not self._opened_at <= clock(now) < self._expires_at:
            self.close()
            raise MemoryBlocked("scratch_expired")
        snapshot = self._snapshot
        self.close()
        return snapshot

    def close(self):
        self._state = "closed"
        self._identity = self._snapshot = self._expires_at = self._opened_at = None


def review_history(ledger, *, request_id, subject_sha256, candidate_sha256, capsule_sha256,
                   trusted_audit_tail, now):
    """Read a bounded, redacted historical reference. No runner call, write, or approval."""
    require_digests(request_id=request_id, subject_sha256=subject_sha256, candidate_sha256=candidate_sha256,
                    capsule_sha256=capsule_sha256, trusted_audit_tail=trusted_audit_tail)
    now = clock(now)
    try:
        with ledger.transaction():
            ledger.verify(trusted_audit_tail)
            row = ledger.db.execute(
                "SELECT * FROM shared_gate_audit WHERE request_id=?", (request_id,)
            ).fetchone()
            need(row is not None, "missing_run_history", ("run_history",))
            receipt = json.loads(row["receipt"])
            finished = ledger.db.execute(
                "SELECT state,result,result_sha256 FROM bound_review_runs WHERE request_id=?", (request_id,)
            ).fetchone()
            need(finished is not None and finished["state"] == "finished",
                 "missing_finished_run", ("finished_run",))
            result = json.loads(finished["result"])
            audit = result["audit"]
            need(fingerprint(result) == finished["result_sha256"] and result["request_id"] == request_id
                 and result["authorized"] is False and result["release_authorized"] is False
                 and audit["receipt"] == receipt and audit["receipt_sha256"] == row["receipt_sha256"]
                 and audit["audit_chain_sha256"] == row["chain_sha256"],
                 "unverified_history_provenance")
    except MemoryBlocked:
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise MemoryBlocked("unverified_history_provenance") from None
    policy = fingerprint(policy_document(BOUND_POLICY_VERSION))
    need(isinstance(receipt, dict) and (receipt.get("mode"), receipt.get("operation"),
         receipt.get("policy_version"), receipt.get("policy_sha256"), receipt.get("request_id"),
         receipt.get("subject_sha256"), receipt.get("candidate_sha256"), receipt.get("capsule_sha256"))
         == ("bound_review_shadow_only", OPERATION, BOUND_POLICY_VERSION, policy, request_id,
             subject_sha256, candidate_sha256, capsule_sha256)
         and receipt.get("decision") == "denied" and receipt.get("authorized") is False
         and receipt.get("release_authorized") is False, "history_scope_mismatch")
    need(type(row["recorded_at"]) is int and 0 <= now - row["recorded_at"] < HISTORY_REUSE_SECONDS,
         "history_outside_reuse_window")
    return {"version": MEMORY_VERSION, "layer": "run_history", "request_id": request_id,
            "receipt_sha256": row["receipt_sha256"], "audit_chain_sha256": row["chain_sha256"],
            "recorded_at": row["recorded_at"], "usage": "historical_reference_only",
            "authorized": False, "release_authorized": False}


def approved_knowledge(record, *, trusted_owner_digest, scope_sha256, verified_evidence_sha256, now):
    """Resolve an operator-pinned precedent reference without minting or promoting one."""
    require_digests(trusted_owner_digest=trusted_owner_digest, scope_sha256=scope_sha256,
                    verified_evidence_sha256=verified_evidence_sha256)
    need(record is not None, "missing_approved_knowledge", ("owner_approved_record",))
    now = clock(now)
    need(isinstance(record, dict) and set(record) == KNOWLEDGE_KEYS and record["version"] == MEMORY_VERSION
         and all(is_digest(record[key]) for key in ("scope_sha256", "evidence_sha256", "precedent_sha256"))
         and type(record["issued_at"]) is int and type(record["expires_at"]) is int,
         "invalid_knowledge_record")
    record_digest = fingerprint(record)
    need(hmac.compare_digest(record_digest, trusted_owner_digest), "unverified_owner_approval")
    need(record["scope_sha256"] == scope_sha256 and record["evidence_sha256"] == verified_evidence_sha256,
         "knowledge_scope_or_evidence_mismatch")
    need(0 < record["expires_at"] - record["issued_at"] <= KNOWLEDGE_MAX_SECONDS
         and 0 <= record["issued_at"] <= now < record["expires_at"], "knowledge_outside_reuse_window")
    return {"version": MEMORY_VERSION, "layer": "approved_knowledge", "record_sha256": record_digest,
            "precedent_sha256": record["precedent_sha256"], "usage": "advisory_reference_only",
            "authorized": False, "release_authorized": False}
