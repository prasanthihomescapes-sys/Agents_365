"""Task-scoped, non-secret permits for one fixed simulated Studio operation."""
import hmac
import json
import sqlite3
import time

from core import encode, fingerprint
from studio_memory import MemoryBlocked, require_digests
from studio_shared_gates import GateError
from studio_work_order import check

VERSION = "studio-simulated-capability-v1"
OPERATION = "simulate_candidate_evidence_check"
SCENARIOS = frozenset(("complete", "retry_once"))
MAX_SECONDS = 120
MAX_ATTEMPTS = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS simulated_capability_attempts (
    action_id TEXT NOT NULL,
    attempt INTEGER NOT NULL CHECK(attempt BETWEEN 1 AND 2),
    receipt_sha256 TEXT NOT NULL,
    receipt TEXT NOT NULL,
    PRIMARY KEY(action_id, attempt)
);
CREATE TRIGGER IF NOT EXISTS simulated_attempt_no_update BEFORE UPDATE ON simulated_capability_attempts
BEGIN SELECT RAISE(ABORT,'immutable simulated attempt'); END;
CREATE TRIGGER IF NOT EXISTS simulated_attempt_no_delete BEFORE DELETE ON simulated_capability_attempts
BEGIN SELECT RAISE(ABORT,'immutable simulated attempt'); END;
"""


class CapabilityBlocked(GateError):
    def __init__(self, reason, *, missing=()):
        super().__init__(reason)
        self.reason = reason
        self.missing_evidence = tuple(missing)

    def outcome(self):
        return {"status": "simulation_blocked", "reason": self.reason,
                "missing_evidence": list(self.missing_evidence), "external_effect": False,
                "authorized": False, "release_authorized": False}


def need(condition, reason, *, missing=()):
    if not condition:
        raise CapabilityBlocked(reason, missing=missing)


def moment(now):
    value = int(time.time()) if now is None else now
    need(type(value) is int and 0 <= value < 10**12, "invalid_capability_clock")
    return value


def digests(**references):
    try:
        require_digests(**references)
    except MemoryBlocked as exc:
        raise CapabilityBlocked(exc.reason.replace("memory", "capability"),
                                missing=exc.missing_evidence) from None


def bound_scope(repo, packet, order, approved_order, current):
    missing = [key for key, value in (("packet", packet), ("work_order", order)) if value is None]
    need(not missing, "missing_capability_evidence", missing=missing)
    digests(approved_work_order_sha256=approved_order)
    try:
        return check(repo, packet, order, approved_order, now=current)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise CapabilityBlocked("work_order_provenance_unverified") from None


def body(scope, order, scenario, attempt, issued_at, expires_at):
    need(type(scenario) is str and scenario in SCENARIOS, "unknown_simulation_scenario")
    need(type(attempt) is int and 1 <= attempt <= MAX_ATTEMPTS, "attempt_outside_retry_budget")
    need(type(issued_at) is int and type(expires_at) is int
         and order["created_at"] <= issued_at < expires_at <= order["expires_at"]
         and expires_at - issued_at <= MAX_SECONDS, "invalid_capability_window")
    action = fingerprint([VERSION, OPERATION, order["job_id"], scope["work_order_sha256"],
                          scope["candidate_sha256"]])
    return {
        "version": VERSION, "mode": "fixture_only", "operation": OPERATION,
        "job_id": order["job_id"], "packet_sha256": order["packet_sha256"], "action_id": action,
        "work_order_sha256": scope["work_order_sha256"], "candidate_sha256": scope["candidate_sha256"],
        "scenario": scenario, "attempt": attempt, "issued_at": issued_at, "expires_at": expires_at,
    }


def issue(repo, packet, order, approved_order, *, scenario, attempt, now=None):
    """Issue a non-secret, task-scoped permit reference from trusted controller inputs."""
    current = moment(now)
    scope = bound_scope(repo, packet, order, approved_order, current)
    permit = body(scope, order, scenario, attempt, current, min(current + MAX_SECONDS, order["expires_at"]))
    return {"permit": permit, "permit_sha256": fingerprint(permit), "authorized": False,
            "external_effect": False, "release_authorized": False}


def receipt_for(permit, permit_sha256):
    retryable = permit["scenario"] == "retry_once" and permit["attempt"] == 1
    return {
        "request_id": fingerprint([permit["action_id"], permit["attempt"]]),
        "action_id": permit["action_id"], "attempt": permit["attempt"], "job_id": permit["job_id"],
        "work_order_sha256": permit["work_order_sha256"], "candidate_sha256": permit["candidate_sha256"],
        "permit_sha256": permit_sha256, "scenario": permit["scenario"], "version": VERSION,
        "mode": "fixture_only", "operation": OPERATION,
        "status": "retryable_no_effect" if retryable else "simulation_completed",
        "reason": "fixture_transient_no_effect" if retryable else "fixture_evidence_check_recorded",
        "external_effect": False, "authorized": False, "release_authorized": False,
    }


def load_attempts(ledger, action_id):
    rows = ledger.db.execute(
        "SELECT * FROM simulated_capability_attempts WHERE action_id=? ORDER BY attempt", (action_id,)
    ).fetchall()
    results = []
    for index, row in enumerate(rows, 1):
        receipt = json.loads(row["receipt"])
        request_id = fingerprint([action_id, index])
        seen = ledger.db.execute("SELECT receipt_sha256,receipt FROM shared_gate_audit WHERE request_id=?",
                                 (request_id,)).fetchone()
        need(row["attempt"] == index and receipt["attempt"] == index and receipt["action_id"] == action_id
             and receipt["request_id"] == request_id and receipt["authorized"] is False
             and receipt["external_effect"] is False and receipt["release_authorized"] is False
             and seen is not None and seen["receipt_sha256"] == row["receipt_sha256"] == fingerprint(receipt)
             and seen["receipt"] == row["receipt"], "simulation_audit_provenance_unverified")
        results.append(receipt)
    return results


def simulate(repo, packet, order, approved_order, permit, approved_permit, ledger, *, now=None):
    """No tool interface: the only possible effect is an atomic local simulation receipt."""
    need(permit is not None, "missing_capability_evidence", missing=("permit",))
    digests(approved_permit_sha256=approved_permit)
    current = moment(now)
    scope = bound_scope(repo, packet, order, approved_order, current)
    need(isinstance(permit, dict), "invalid_permit")
    expected = body(scope, order, permit.get("scenario"), permit.get("attempt"),
                    permit.get("issued_at"), permit.get("expires_at"))
    need(permit == expected and hmac.compare_digest(fingerprint(expected), approved_permit),
         "capability_provenance_unverified")
    need(permit["issued_at"] <= current < permit["expires_at"], "capability_expired_or_not_yet_active")
    desired = receipt_for(expected, approved_permit)
    try:
        ledger.db.executescript(SCHEMA)
        with ledger.transaction():
            ledger.verify()
            # Revalidate after acquiring the lock; a changed snapshot is not a valid replay.
            current = moment(now)
            need(permit["issued_at"] <= current < permit["expires_at"], "capability_expired_or_not_yet_active")
            need(bound_scope(repo, packet, order, approved_order, current) == scope,
                 "capability_provenance_unverified")
            need(permit["issued_at"] <= moment(now) < permit["expires_at"], "capability_expired_or_not_yet_active")
            prior = load_attempts(ledger, permit["action_id"])
            attempt = permit["attempt"]
            need(all(all(old[key] == desired[key] for key in ("job_id", "work_order_sha256",
                                                             "candidate_sha256", "scenario"))
                     for old in prior), "action_scope_or_scenario_changed")
            if attempt <= len(prior):
                need(prior[attempt - 1] == desired, "attempt_cannot_be_redefined")
                return {**desired, "replayed": True}
            need(attempt == len(prior) + 1, "missing_predecessor_attempt", missing=("predecessor_attempt",))
            need(not prior or prior[-1]["status"] == "retryable_no_effect", "action_already_completed")
            existing = ledger.db.execute("SELECT 1 FROM shared_gate_audit WHERE request_id=?",
                                         (desired["request_id"],)).fetchone()
            need(existing is None, "missing_attempt_record_reconcile", missing=("attempt_record",))
            audit = ledger._record(desired)
            ledger.db.execute("INSERT INTO simulated_capability_attempts VALUES (?,?,?,?)",
                              (desired["action_id"], attempt, audit["receipt_sha256"], encode(desired)))
        return {**desired, "replayed": False}
    except CapabilityBlocked:
        raise
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError, AttributeError, RecursionError):
        raise CapabilityBlocked("simulation_audit_failed_reconcile") from None
