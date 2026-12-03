import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_shared_gates import AuditLedger
from studio_simulated_capability import CapabilityBlocked, issue, simulate
from studio_work_order import REPOSITORY, draft

PATH = "orchestrator/synthetic_proof.py"


class SimulatedCapabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        brief = normalize("Review a scoped fixture", "Maintenance", "Verify capability boundaries",
                          "No external effect\nRequire exact staged evidence")
        cls.packet = run_studio(Path(temp.name), brief)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        (self.repo / "orchestrator").mkdir(parents=True)
        self.git("init", "-q")
        self.git("remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
        self.stage("sample = 'baseline'\n")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture")
        work = draft(self.repo, self.packet, fingerprint(self.packet), [PATH], 180, now=1000)
        self.order = work["work_order"]
        self.pin = work["work_order_sha256"]
        self.stage("sample = 'candidate'\n")
        self.ledger = AuditLedger(self.root / "audit.sqlite")
        self.addCleanup(self.ledger.close)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True, timeout=10)

    def stage(self, payload):
        (self.repo / PATH).write_text(payload)
        self.git("add", PATH)

    def permit(self, scenario="complete", attempt=1, now=1001):
        return issue(self.repo, self.packet, self.order, self.pin, scenario=scenario, attempt=attempt, now=now)

    def run_once(self, envelope, now=1002, pin="from_controller"):
        return simulate(self.repo, self.packet, self.order, self.pin, envelope["permit"],
                        envelope["permit_sha256"] if pin == "from_controller" else pin, self.ledger, now=now)

    def test_exact_replay_is_one_redacted_record_even_after_reopen(self):
        lease = self.permit()
        first = self.run_once(lease)
        with closing(AuditLedger(self.root / "audit.sqlite")) as reopened:
            replay = simulate(self.repo, self.packet, self.order, self.pin, lease["permit"],
                              lease["permit_sha256"], reopened, now=1003)
        self.assertFalse(first["replayed"])
        self.assertTrue(replay["replayed"])
        self.assertEqual(first["request_id"], replay["request_id"])
        self.assertFalse(first["authorized"])
        self.assertFalse(first["external_effect"])
        self.assertFalse(first["release_authorized"])
        self.assertEqual(self.ledger.verify()["records"], 1)
        self.assertNotIn("sample = 'candidate'", str(first))

    def test_retry_has_stable_action_and_distinct_audit_entry(self):
        first = self.run_once(self.permit(scenario="retry_once"))
        second = self.run_once(self.permit(scenario="retry_once", attempt=2))
        self.assertEqual(first["status"], "retryable_no_effect")
        self.assertEqual(second["status"], "simulation_completed")
        self.assertEqual(first["action_id"], second["action_id"])
        self.assertNotEqual(first["request_id"], second["request_id"])
        self.assertEqual(self.ledger.verify()["records"], 2)
        with self.assertRaisesRegex(CapabilityBlocked, "attempt_outside_retry_budget"):
            self.permit(scenario="retry_once", attempt=3)

    def test_no_skipping_predecessor_and_no_retry_of_success(self):
        with self.assertRaisesRegex(CapabilityBlocked, "missing_predecessor_attempt") as error:
            self.run_once(self.permit(attempt=2))
        self.assertEqual(error.exception.outcome()["missing_evidence"], ["predecessor_attempt"])
        self.run_once(self.permit())
        with self.assertRaisesRegex(CapabilityBlocked, "action_already_completed"):
            self.run_once(self.permit(attempt=2))
        self.assertEqual(self.ledger.verify()["records"], 1)

    def test_changing_scenario_does_not_create_another_logical_action(self):
        self.run_once(self.permit())
        with self.assertRaisesRegex(CapabilityBlocked, "action_scope_or_scenario_changed"):
            self.run_once(self.permit(scenario="retry_once"))
        self.assertEqual(self.ledger.verify()["records"], 1)

    def test_expiry_is_bounded_by_parent_and_checked_before_replay(self):
        lease = self.permit(now=1170)
        self.assertEqual(lease["permit"]["expires_at"], 1180)
        self.run_once(lease, now=1179)
        with self.assertRaisesRegex(CapabilityBlocked, "work_order_provenance_unverified"):
            self.run_once(lease, now=1180)
        short = self.permit(now=1001)
        self.assertEqual(short["permit"]["expires_at"], 1121)
        with self.assertRaisesRegex(CapabilityBlocked, "capability_expired_or_not_yet_active"):
            self.run_once(short, now=1121)
        with self.assertRaisesRegex(CapabilityBlocked, "capability_expired_or_not_yet_active"):
            self.run_once(short, now=1000)

    def test_time_consumed_by_lock_and_rechecks_cannot_revive_permit(self):
        lease = self.permit()
        before, during, expired = 1120, 1120, 1121
        with patch("studio_simulated_capability.time") as clock:
            clock.time.side_effect = [before, during, expired]
            with self.assertRaisesRegex(CapabilityBlocked, "capability_expired_or_not_yet_active"):
                self.run_once(lease, now=None)
        self.assertEqual(self.ledger.verify()["records"], 0)

    def test_missing_pin_is_declared_wrong_pin_refused(self):
        lease = self.permit()
        with self.assertRaisesRegex(CapabilityBlocked, "missing_capability_evidence") as error:
            self.run_once(lease, pin=None)
        self.assertEqual(error.exception.outcome()["missing_evidence"], ["approved_permit_sha256"])
        with self.assertRaisesRegex(CapabilityBlocked, "capability_provenance_unverified"):
            self.run_once(lease, pin="0" * 64)
        self.assertEqual(self.ledger.verify()["records"], 0)

    def test_rehashed_edited_operation_and_candidate_changes_fail(self):
        lease = self.permit()
        forged = {**lease["permit"], "operation": "external_write"}
        with self.assertRaisesRegex(CapabilityBlocked, "capability_provenance_unverified"):
            self.run_once({"permit": forged, "permit_sha256": fingerprint(forged)})
        self.stage("sample = 'other candidate'\n")
        with self.assertRaisesRegex(CapabilityBlocked, "capability_provenance_unverified"):
            self.run_once(lease)
        self.assertEqual(self.ledger.verify()["records"], 0)

    def test_attempt_redefinition_not_a_second_action(self):
        self.run_once(self.permit())
        with self.assertRaisesRegex(CapabilityBlocked, "attempt_cannot_be_redefined"):
            self.run_once(self.permit(now=1002))
        self.assertEqual(self.ledger.verify()["records"], 1)

    def test_atomic_failure_writes_no_receipt_and_exact_call_can_reconcile(self):
        lease = self.permit()
        original = self.ledger._record

        def fail_after_insert(receipt):
            original(receipt)
            raise sqlite3.OperationalError("do not show private internals")

        with patch.object(self.ledger, "_record", side_effect=fail_after_insert):
            with self.assertRaisesRegex(CapabilityBlocked, "simulation_audit_failed_reconcile") as error:
                self.run_once(lease)
        self.assertNotIn("private internals", str(error.exception))
        self.assertEqual(self.ledger.verify()["records"], 0)
        self.assertFalse(self.run_once(lease)["replayed"])
        self.assertEqual(self.ledger.verify()["records"], 1)


if __name__ == "__main__":
    unittest.main()
