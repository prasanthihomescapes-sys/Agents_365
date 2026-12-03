"""Bind candidate review to observed local evidence, never caller attestations."""
import argparse
import hmac
import json
import sqlite3
import sys
from pathlib import Path

from core import encode, fingerprint
from studio_packet_verify import InvalidPacket, is_digest, load_packet, verify_packet
from studio_shared_gates import AuditLedger, BOUND_POLICY_VERSION, GateError, policy_document, require
from studio_verification_runner import RunnerError, prepare, run
from studio_work_order import WorkOrderError, check

SCHEMA = """
CREATE TABLE IF NOT EXISTS bound_review_runs (
    request_id TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK(state IN ('running','finished')),
    result TEXT,
    result_sha256 TEXT,
    CHECK (
       (state='running' AND result IS NULL AND result_sha256 IS NULL)
       OR (state='finished' AND result IS NOT NULL AND result_sha256 IS NOT NULL)
    )
);
CREATE TRIGGER IF NOT EXISTS bound_review_no_rewrite BEFORE UPDATE ON bound_review_runs
WHEN OLD.state != 'running' OR NEW.state != 'finished' OR OLD.request_id != NEW.request_id
BEGIN SELECT RAISE(ABORT,'immutable review handoff'); END;
CREATE TRIGGER IF NOT EXISTS bound_review_no_delete BEFORE DELETE ON bound_review_runs
BEGIN SELECT RAISE(ABORT,'immutable review handoff'); END;
"""


def verify_launch_inputs(repo, packet, order, capsule, approved_capsule_digest, expected_policy_digest):
    policy = policy_document(BOUND_POLICY_VERSION)
    pin = fingerprint(policy)
    require(is_digest(expected_policy_digest) and hmac.compare_digest(expected_policy_digest, pin),
            "The bound review policy digest is not pinned.")
    require(isinstance(capsule, dict) and is_digest(approved_capsule_digest)
            and hmac.compare_digest(fingerprint(capsule), approved_capsule_digest),
            "The separately approved capsule digest does not match.")
    require(capsule.get("profile") == "studio-unit", "Candidate review requires the complete Studio profile.")
    require(isinstance(order, dict) and is_digest(order.get("packet_sha256"))
            and is_digest(capsule.get("work_order_sha256")), "Invalid order or capsule.")
    intake = verify_packet(packet, order["packet_sha256"])
    scope = check(repo, packet, order, capsule["work_order_sha256"])
    expected = prepare(repo, packet, order, capsule["work_order_sha256"],
                       capsule.get("image_id"), capsule["profile"])
    require(expected["capsule"] == capsule and scope["candidate_sha256"] == capsule.get("candidate_sha256"),
            "The candidate or verification policy changed after approval.")
    return policy, intake, scope


def reserve(ledger, request_id):
    ledger.db.executescript(SCHEMA)
    with ledger.transaction():
        prior = ledger.db.execute("SELECT * FROM bound_review_runs WHERE request_id=?",
                                  (request_id,)).fetchone()
        if prior is None:
            ledger.db.execute("INSERT INTO bound_review_runs(request_id,state) VALUES (?,'running')",
                              (request_id,))
            return None
        require(prior["state"] == "finished",
                "Verification outcome is unknown or in progress; reconcile before any new attempt.")
        result = json.loads(prior["result"])
        require(fingerprint(result) == prior["result_sha256"], "Stored handoff does not match its digest.")
        audit = ledger.db.execute(
            "SELECT receipt_sha256,chain_sha256 FROM shared_gate_audit WHERE request_id=?", (request_id,)
        ).fetchone()
        require(audit and audit["receipt_sha256"] == result["audit"]["receipt_sha256"]
                and audit["chain_sha256"] == result["audit"]["audit_chain_sha256"]
                and fingerprint(result["audit"]["receipt"]) == audit["receipt_sha256"],
                "Stored handoff does not match its audit receipt.")
        receipt, proof = result["audit"]["receipt"], result["verification"]
        output = receipt["checks"][2]
        require(result["request_id"] == request_id == receipt["request_id"]
                and result["authorized"] is False and result["release_authorized"] is False
                and receipt["decision"] == "denied" and receipt["release_authorized"] is False
                and receipt["checks"][-1]["passed"] is False
                and result["status"] == ("ready_for_owner_review" if output["passed"] else "verification_blocked")
                and output.get("artifact_sha256") == (fingerprint(proof) if proof is not None else None),
                "Stored handoff contains inconsistent authority or evidence.")
        return result


def runner_check(observed, capsule, approved_capsule_digest):
    """Validate trusted in-process return values; public entrypoints cannot supply observed."""
    bound = (
        isinstance(observed, dict) and observed.get("capsule_sha256") == approved_capsule_digest
        and observed.get("candidate_sha256") == capsule["candidate_sha256"]
        and observed.get("image_id") == capsule["image_id"]
        and observed.get("profile") == capsule["profile"]
        and observed.get("runtime") == "local_docker_only"
        and observed.get("release_authorized") is False
        and is_digest(observed.get("snapshot_sha256")) and is_digest(observed.get("output_sha256"))
        and type(observed.get("exit_code")) is int and type(observed.get("test_suite_passed")) is bool
        and (observed.get("status"), observed["exit_code"] == 0, observed["test_suite_passed"])
        in (("verification_passed", True, True), ("verification_failed", False, False))
    )
    if not bound:
        return False, "unbound_verifier_result", None
    # Store only the fixed proof fields. Arbitrary runner logs or return fields are never copied.
    proof = {key: observed[key] for key in ("capsule_sha256", "candidate_sha256", "snapshot_sha256",
                                           "image_id", "profile", "exit_code", "output_sha256",
                                           "test_suite_passed")}
    passed = proof["test_suite_passed"]
    return passed, "isolated_suite_passed" if passed else "isolated_suite_failed", proof


def review_handoff(repo, packet, order, capsule, approved_capsule_digest, expected_policy_digest, ledger):
    policy, intake, scope = verify_launch_inputs(
        repo, packet, order, capsule, approved_capsule_digest, expected_policy_digest)
    request_id = fingerprint(["studio-bound-review", approved_capsule_digest, expected_policy_digest])
    prior = reserve(ledger, request_id)
    if prior is not None:
        return {**prior, "reused_recorded_verification": True}

    try:
        observed = run(repo, packet, order, capsule, approved_capsule_digest)
    except (RunnerError, WorkOrderError, InvalidPacket, OSError):
        passed, reason, proof = False, "verification_unavailable", None
    else:
        passed, reason, proof = runner_check(observed, capsule, approved_capsule_digest)

    controls = [
        (True, "anchored_intake_verified", fingerprint(intake)),
        (True, "approved_scope_matches", fingerprint(scope)),
        (passed, reason, fingerprint(proof) if proof is not None else None),
        (False, "separate_human_precedent_required", None),
    ]
    checks = [
        {"gate_id": gate["gate_id"], "layer": gate["layer"], "passed": ok, "reason": code,
         **({"artifact_sha256": artifact} if artifact else {})}
        for gate, (ok, code, artifact) in zip(policy["gates"], controls, strict=True)
    ]
    receipt = {
        "request_id": request_id, "mode": policy["mode"], "operation": policy["operation"],
        "policy_version": policy["version"], "policy_sha256": expected_policy_digest,
        "subject_sha256": intake["packet_sha256"], "candidate_sha256": scope["candidate_sha256"],
        "capsule_sha256": approved_capsule_digest, "decision": "denied",
        "reason": "separate_human_precedent_required" if passed else "required_gate_not_met",
        "checks": checks, "authorized": False, "release_authorized": False,
    }
    with ledger.transaction():
        audit = ledger._record(receipt)
        result = {
            "status": "ready_for_owner_review" if passed else "verification_blocked",
            "request_id": request_id, "verification": proof, "audit": audit,
            "authorized": False, "release_authorized": False,
        }
        row = ledger.db.execute(
            "UPDATE bound_review_runs SET state='finished',result=?,result_sha256=? "
            "WHERE request_id=? AND state='running'", (encode(result), fingerprint(result), request_id)
        )
        require(row.rowcount == 1, "Verification reservation changed before recording.")
    return {**result, "reused_recorded_verification": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("order", type=Path)
    parser.add_argument("capsule", type=Path)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--approved-capsule-digest", required=True)
    parser.add_argument("--review-policy-digest", required=True)
    args = parser.parse_args(argv)
    ledger = None
    try:
        packet, order, capsule = (load_packet(x) for x in (args.packet, args.order, args.capsule))
        require(isinstance(order, dict) and "work_order" in order and isinstance(capsule, dict)
                and "capsule" in capsule, "Invalid review input envelope.")
        ledger = AuditLedger(args.ledger)
        result = review_handoff(args.repo, packet, order["work_order"], capsule["capsule"],
                                args.approved_capsule_digest, args.review_policy_digest, ledger)
    except (GateError, RunnerError, WorkOrderError, InvalidPacket) as exc:
        print(f"Rejected: {exc}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, ValueError, RecursionError):
        print("Rejected: unreadable local review evidence.", file=sys.stderr)
        return 1
    finally:
        if ledger is not None:
            ledger.close()
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "ready_for_owner_review" else 1


if __name__ == "__main__":
    raise SystemExit(main())
