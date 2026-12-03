import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_review_handoff import review_handoff
from studio_shared_gates import AuditLedger, BOUND_POLICY_VERSION, GateError, evaluate_shadow, policy_document
from studio_verification_runner import RunnerError, prepare
from studio_work_order import REPOSITORY, draft

PATH = "orchestrator/fixture.py"
IMAGE = "sha256:" + "a" * 64
PIN = fingerprint(policy_document(BOUND_POLICY_VERSION))


class ReviewHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workspace = tempfile.TemporaryDirectory()
        cls.addClassCleanup(workspace.cleanup)
        brief = normalize("Bind a staged candidate", "Maintenance", "Use only observed evidence.",
                          "Run approved code once\nRequire owner precedent separately")
        cls.packet = run_studio(Path(workspace.name), brief)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        (self.repo / "orchestrator").mkdir(parents=True)
        self.git("init", "-q")
        self.git("remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
        (self.repo / PATH).write_text("initial = True\n")
        self.git("add", "--", PATH)
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture")
        self.order = draft(self.repo, self.packet, fingerprint(self.packet), [PATH], 180)
        self.stage("candidate = True\n")
        self.capsule = self.prepare("studio-unit")
        self.audit = AuditLedger(self.root / "audit.sqlite")
        self.addCleanup(self.audit.close)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True, timeout=10)

    def stage(self, text):
        (self.repo / PATH).write_text(text)
        self.git("add", "--", PATH)

    def prepare(self, profile):
        return prepare(self.repo, self.packet, self.order["work_order"],
                       self.order["work_order_sha256"], IMAGE, profile)

    def result(self, pin=PIN, approved=None):
        return review_handoff(self.repo, self.packet, self.order["work_order"], self.capsule["capsule"],
                              approved or self.capsule["capsule_sha256"], pin, self.audit)

    def runner_result(self, success=True):
        return {
            "capsule_sha256": self.capsule["capsule_sha256"],
            "candidate_sha256": self.capsule["capsule"]["candidate_sha256"],
            "image_id": IMAGE, "profile": "studio-unit", "snapshot_sha256": "c" * 64,
            "output_sha256": "d" * 64, "runtime": "local_docker_only", "release_authorized": False,
            "status": "verification_passed" if success else "verification_failed",
            "exit_code": 0 if success else 1, "test_suite_passed": success,
            "unused_log": "DO-NOT-LOG-RAW-CANARY",
        }

    def test_observed_technical_pass_still_requires_human_precedent(self):
        with patch("studio_review_handoff.run", return_value=self.runner_result()) as runner:
            outcome = self.result()
        runner.assert_called_once()
        self.assertEqual(outcome["status"], "ready_for_owner_review")
        receipt = outcome["audit"]["receipt"]
        self.assertEqual([c["passed"] for c in receipt["checks"]], [True, True, True, False])
        self.assertEqual(receipt["decision"], "denied")
        self.assertFalse(outcome["release_authorized"])
        self.assertEqual(self.audit.verify(outcome["audit"]["audit_chain_sha256"])["records"], 1)
        self.assertNotIn(b"DO-NOT-LOG-RAW-CANARY", (self.root / "audit.sqlite").read_bytes())

    def test_exact_replay_returns_receipt_without_running_again(self):
        with patch("studio_review_handoff.run", return_value=self.runner_result()) as runner:
            first = self.result()
            second = self.result()
        runner.assert_called_once()
        self.assertFalse(first["reused_recorded_verification"])
        self.assertTrue(second["reused_recorded_verification"])
        self.assertEqual(first["audit"], second["audit"])
        self.assertEqual(self.audit.verify()["records"], 1)

    def test_unknown_execution_outcome_blocks_retry(self):
        with patch("studio_review_handoff.run", side_effect=RuntimeError("ambiguous process stop")) as runner:
            with self.assertRaisesRegex(RuntimeError, "ambiguous"):
                self.result()
            with self.assertRaisesRegex(GateError, "reconcile"):
                self.result()
        runner.assert_called_once()
        self.assertEqual(self.audit.verify()["records"], 0)

    def test_unavailable_runner_never_becomes_ready_or_retries(self):
        with patch("studio_review_handoff.run", side_effect=RunnerError("raw internal detail")) as runner:
            result = self.result()
            replay = self.result()
        runner.assert_called_once()
        self.assertEqual(result["status"], "verification_blocked")
        self.assertIsNone(result["verification"])
        self.assertEqual(result["audit"]["receipt"]["checks"][2]["reason"], "verification_unavailable")
        self.assertTrue(replay["reused_recorded_verification"])

    def test_verified_test_failure_stays_blocked(self):
        with patch("studio_review_handoff.run", return_value=self.runner_result(False)):
            result = self.result()
        self.assertEqual(result["status"], "verification_blocked")
        self.assertEqual(result["audit"]["receipt"]["checks"][2]["reason"], "isolated_suite_failed")
        self.assertFalse(result["release_authorized"])

    def test_runner_result_for_different_candidate_or_status_is_rejected(self):
        observed = self.runner_result()
        observed.update(candidate_sha256="0" * 64)
        with patch("studio_review_handoff.run", return_value=observed):
            result = self.result()
        self.assertEqual(result["status"], "verification_blocked")
        self.assertEqual(result["audit"]["receipt"]["checks"][2]["reason"], "unbound_verifier_result")

    def test_unpinned_policy_or_capsule_rejected_before_runner(self):
        with patch("studio_review_handoff.run") as runner:
            with self.assertRaisesRegex(GateError, "policy digest"):
                self.result(pin="0" * 64)
            with self.assertRaisesRegex(GateError, "capsule digest"):
                self.result(approved="0" * 64)
        runner.assert_not_called()

    def test_drift_before_replay_prevents_claiming_current_proof(self):
        with patch("studio_review_handoff.run", return_value=self.runner_result()) as runner:
            self.result()
            self.stage("changed = True\n")
            with self.assertRaisesRegex(GateError, "changed after approval"):
                self.result()
        runner.assert_called_once()

    def test_syntax_success_cannot_substitute_for_full_suite(self):
        self.capsule = self.prepare("syntax")
        with patch("studio_review_handoff.run") as runner:
            with self.assertRaisesRegex(GateError, "complete Studio profile"):
                self.result()
        runner.assert_not_called()

    def test_fixture_entrypoint_cannot_supply_authority_for_bound_review(self):
        request = {"request_id": "1" * 64, "candidate_sha256": "2" * 64, "subject_sha256": "3" * 64,
                   "policy_version": BOUND_POLICY_VERSION, "operation": "review_candidate"}
        result = evaluate_shadow(request, [{"caller_claim": "passed"}], PIN, advisory_score=100)
        self.assertEqual(result["reason"], "bound_policy_rejects_caller_evidence")
        self.assertFalse(result["authorized"])

    def test_finished_run_cannot_be_changed_or_deleted_normally(self):
        with patch("studio_review_handoff.run", return_value=self.runner_result()):
            self.result()
        for sql in ("UPDATE bound_review_runs SET result='{}'", "DELETE FROM bound_review_runs"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.audit.db.execute(sql)


if __name__ == "__main__":
    unittest.main()
