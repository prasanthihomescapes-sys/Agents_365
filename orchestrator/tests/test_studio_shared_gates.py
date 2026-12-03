import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from core import fingerprint
from studio_shared_gates import (
    AuditLedger, GateError, OPERATION, POLICY_VERSION, evaluate_shadow, policy_document,
)

ROOT = Path(__file__).resolve().parents[1]
NOW = 10000
PIN = fingerprint(policy_document())


def example(now=NOW):
    request = {
        "request_id": "1" * 64, "operation": OPERATION, "policy_version": POLICY_VERSION,
        "subject_sha256": "2" * 64, "candidate_sha256": "3" * 64,
    }
    evidence = [
        {
            "gate_id": g["gate_id"], "issuer": g["fixture_issuer"], "mode": "fixture",
            "policy_sha256": PIN, "subject_sha256": request["subject_sha256"],
            "candidate_sha256": request["candidate_sha256"], "artifact_sha256": str(i + 4) * 64,
            "issued_at": now - 1, "expires_at": now + 30, "passed": True,
        }
        for i, g in enumerate(policy_document()["gates"])
    ]
    return request, evidence


class ShadowGateTests(unittest.TestCase):
    def setUp(self):
        self.req, self.evidence = example()

    def evaluate(self, score=None, pin=PIN):
        return evaluate_shadow(self.req, self.evidence, pin, advisory_score=score, now=NOW)

    def test_four_layers_pass_only_as_simulation(self):
        r = self.evaluate()
        self.assertEqual(r["decision"], "would_pass")
        self.assertEqual([row["layer"] for row in r["checks"]], ["input", "tool", "output", "policy"])
        self.assertTrue(all(row["passed"] for row in r["checks"]))
        self.assertFalse(r["authorized"])
        self.assertFalse(r["release_authorized"])

    def test_failed_gate_cannot_be_overridden_by_a_perfect_score(self):
        self.evidence[1]["passed"] = False
        r = self.evaluate(score=100)
        self.assertEqual(r["decision"], "denied")
        self.assertEqual(r["advisory_score"], 100)
        self.assertEqual(r["checks"][1]["reason"], "required_gate_failed")

    def test_unpinned_or_unknown_policy_is_denied(self):
        self.assertEqual(self.evaluate(pin="0" * 64)["reason"], "policy_digest_not_pinned")
        self.req["policy_version"] = "external-instructions-do-not-log"
        r = self.evaluate()
        self.assertEqual(r["reason"], "unknown_policy_version")
        self.assertIsNone(r["policy_version"])

    def test_missing_policy_or_duplicate_evidence_is_denied(self):
        lost = self.evidence.pop()
        r = self.evaluate()
        self.assertEqual(r["decision"], "denied")
        self.assertEqual(r["checks"][-1]["reason"], "missing_evidence")
        self.evidence.append(self.evidence[0])
        self.assertEqual(self.evaluate()["reason"], "invalid_evidence_set")
        self.evidence[-1] = lost

    def test_wrong_issuer_does_not_get_independence_credit(self):
        self.evidence[2]["issuer"] = "fixture-builder"
        r = self.evaluate()
        self.assertEqual(r["decision"], "denied")
        self.assertEqual(r["checks"][2]["reason"], "wrong_evidence_source")
        self.assertNotIn("artifact_sha256", r["checks"][2])

    def test_stale_candidate_policy_and_expired_evidence_are_denied(self):
        self.evidence[0]["candidate_sha256"] = "e" * 64
        self.evidence[1]["policy_sha256"] = "f" * 64
        self.evidence[3]["expires_at"] = NOW
        r = self.evaluate()
        self.assertEqual(r["decision"], "denied")
        self.assertEqual([r["checks"][i]["reason"] for i in (0, 1, 3)],
                         ["evidence_scope_mismatch", "evidence_scope_mismatch", "evidence_not_current"])

    def test_release_operation_not_available(self):
        self.req["operation"] = "release"
        r = self.evaluate(score=100)
        self.assertEqual(r["reason"], "operation_not_allowed")
        self.assertFalse(r["release_authorized"])

    def test_evidence_schema_never_echoes_raw_text(self):
        self.evidence[1]["raw_prompt"] = "DO-NOT-PERSIST-PRIVATE-CANARY"
        r = self.evaluate()
        self.assertEqual(r["checks"][1]["reason"], "invalid_evidence")
        self.assertNotIn("PRIVATE-CANARY", json.dumps(r))


class LedgerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "audit.sqlite"
        self.ledger = AuditLedger(self.path)
        self.addCleanup(self.ledger.close)
        self.req, self.evidence = example()

    def test_exact_replay_is_idempotent_and_chain_anchors(self):
        a = self.ledger.evaluate(self.req, self.evidence, PIN, now=NOW)
        self.assertEqual(self.ledger.evaluate(self.req, self.evidence, PIN, now=NOW), a)
        self.req["request_id"] = "a" * 64
        b = self.ledger.evaluate(self.req, self.evidence, PIN, now=NOW)
        self.assertNotEqual(a["audit_chain_sha256"], b["audit_chain_sha256"])
        proof = self.ledger.verify(expected_tail=b["audit_chain_sha256"])
        self.assertEqual(proof["records"], 2)
        self.assertTrue(proof["anchored"])
        with self.assertRaisesRegex(GateError, "tail"):
            self.ledger.verify(expected_tail=a["audit_chain_sha256"])

    def test_ledger_cannot_rewrite_or_reuse_a_changed_decision(self):
        self.ledger.evaluate(self.req, self.evidence, PIN, now=NOW)
        self.evidence[0]["passed"] = False
        with self.assertRaisesRegex(GateError, "different decision"):
            self.ledger.evaluate(self.req, self.evidence, PIN, now=NOW)
        for sql in ("UPDATE shared_gate_audit SET receipt='{}'", "DELETE FROM shared_gate_audit"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.ledger.db.execute(sql)
        self.assertEqual(self.ledger.verify()["records"], 1)

    def test_denied_receipt_is_redacted_on_disk(self):
        self.req["raw_prompt"] = "SECRET-CANARY-NOT-FOR-DISK"
        observed = self.ledger.evaluate(self.req, self.evidence, PIN, now=NOW)
        self.assertEqual(observed["receipt"]["decision"], "denied")
        self.assertNotIn(b"SECRET-CANARY", self.path.read_bytes())

    def test_cli_records_pass_as_shadow_and_denial_as_nonzero(self):
        req, evidence = example(int(time.time()))
        source = self.path.with_name("fixture.json")
        document = {"request": req, "evidence": evidence, "advisory_score": 100}
        source.write_text(json.dumps(document))
        cmd = [sys.executable, str(ROOT / "studio_shared_gates.py"), "shadow", str(source),
               "--policy-digest", PIN, "--ledger", str(self.path)]
        allowed = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertFalse(json.loads(allowed.stdout)["receipt"]["authorized"])
        req["request_id"] = "b" * 64
        document["evidence"] = evidence[:-1]
        source.write_text(json.dumps(document))
        denied = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        self.assertEqual(denied.returncode, 1)
        self.assertEqual(json.loads(denied.stdout)["receipt"]["reason"], "required_gate_not_met")


if __name__ == "__main__":
    unittest.main()
