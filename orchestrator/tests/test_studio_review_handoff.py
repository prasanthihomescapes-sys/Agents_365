import json
import os
import sqlite3
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_memory import HISTORY_REUSE_SECONDS, MemoryBlocked, review_history
from studio_review_handoff import ReviewBlocked, review_handoff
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
        objects = []
        for path in (PATH,):
            oid = self.git("rev-parse", ":" + path).strip()
            objects.append([path, "100644", oid])
        return {
            "capsule_sha256": self.capsule["capsule_sha256"],
            "candidate_sha256": self.capsule["capsule"]["candidate_sha256"],
            "image_id": IMAGE, "profile": "studio-unit", "snapshot_sha256": fingerprint(objects),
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
        self.assertEqual(receipt["expected_snapshot_sha256"], outcome["verification"]["snapshot_sha256"])
        self.assertEqual(receipt["checks"][2]["verified_source"], "isolated-runner")
        self.assertEqual(receipt["checks"][3]["missing_evidence"], ["owner_approved_precedent"])
        self.assertIsNone(receipt["checks"][3]["verified_source"])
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
            with self.assertRaisesRegex(ReviewBlocked, "reconcile") as blocked:
                self.result()
            self.assertNotIn("ambiguous process stop", str(blocked.exception))
            self.assertEqual(blocked.exception.outcome()["missing_evidence"], ["isolated_suite_result"])
            with self.assertRaisesRegex(ReviewBlocked, "reconcile"):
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
        check = result["audit"]["receipt"]["checks"][2]
        self.assertEqual(check["reason"], "verification_unavailable")
        self.assertEqual(check["missing_evidence"], ["isolated_suite_result"])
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

    def test_missing_entire_result_is_declared_and_exact_replay_does_not_retry(self):
        with patch("studio_review_handoff.run", return_value=None) as runner:
            outcome = self.result()
            replay = self.result()
        runner.assert_called_once()
        self.assertEqual(outcome["status"], "verification_blocked")
        self.assertEqual(outcome["reason"], "missing_verifier_result")
        self.assertEqual(outcome["audit"]["receipt"]["checks"][2]["missing_evidence"], ["isolated_suite_result"])
        self.assertEqual(outcome["audit"], replay["audit"])
        self.assertFalse(outcome["authorized"])

    def test_null_and_omitted_fields_are_named_without_crediting_source(self):
        observed = self.runner_result()
        observed["output_sha256"] = None
        del observed["snapshot_sha256"]
        with patch("studio_review_handoff.run", return_value=observed):
            outcome = self.result()
            replay = self.result()
        check = outcome["audit"]["receipt"]["checks"][2]
        self.assertEqual(check["reason"], "missing_verifier_fields")
        self.assertEqual(check["missing_evidence"], ["output_sha256", "snapshot_sha256"])
        self.assertIsNone(check["verified_source"])
        self.assertNotIn("artifact_sha256", check)
        self.assertEqual(outcome["audit"], replay["audit"])
        self.assertFalse(outcome["release_authorized"])

    def test_valid_digest_for_other_snapshot_never_counts_as_provenance(self):
        observed = {**self.runner_result(), "snapshot_sha256": "f" * 64}
        with patch("studio_review_handoff.run", return_value=observed):
            outcome = self.result()
        self.assertEqual(outcome["reason"], "verifier_snapshot_mismatch")
        self.assertIsNone(outcome["verification"])
        self.assertFalse(outcome["authorized"])

    def test_proof_observed_after_approval_expiry_stays_blocked(self):
        from types import SimpleNamespace

        expiry = self.capsule["capsule"]["expires_at"]
        seconds = iter([expiry - 1, expiry])
        with patch("studio_review_handoff.run", return_value=self.runner_result()) as runner, patch(
                "studio_review_handoff.time", SimpleNamespace(time=lambda: next(seconds))):
            outcome = self.result()
        runner.assert_called_once()
        self.assertEqual(outcome["reason"], "verification_expired")
        self.assertIsNone(outcome["verification"])
        self.assertFalse(outcome["authorized"])

    def test_stale_version_does_not_accept_previous_policy_pin(self):
        outdated = policy_document(BOUND_POLICY_VERSION)
        outdated["version"] = "studio-shared-gates-bound-v1"
        outdated["gates"][2]["required_evidence"] = "in-process isolated Studio suite result"
        with patch("studio_review_handoff.run") as runner:
            with self.assertRaises(ReviewBlocked) as blocked:
                self.result(pin=fingerprint(outdated))
        runner.assert_not_called()
        self.assertEqual(blocked.exception.outcome()["reason"], "unverified_policy_provenance")

    def test_audit_write_failure_is_explicit_and_holds_reserved_run(self):
        with patch("studio_review_handoff.run", return_value=self.runner_result()) as runner:
            with patch.object(self.audit, "_record", side_effect=sqlite3.OperationalError("private audit path")):
                with self.assertRaises(ReviewBlocked) as blocked:
                    self.result()
            with self.assertRaisesRegex(ReviewBlocked, "reconcile"):
                self.result()
        runner.assert_called_once()
        result = blocked.exception.outcome()
        self.assertEqual(result["reason"], "audit_recording_failed")
        self.assertEqual(result["missing_evidence"], ["committed_audit_receipt"])
        self.assertFalse(result["authorized"])
        self.assertNotIn("private audit path", str(result))
        self.assertEqual(self.audit.verify()["records"], 0)

    def test_unverifiable_audit_never_returns_replay(self):
        with patch("studio_review_handoff.run", return_value=self.runner_result()) as runner:
            self.result()
            with patch.object(self.audit, "verify", side_effect=GateError("audit chain mismatch")):
                with self.assertRaises(ReviewBlocked) as blocked:
                    self.result()
        runner.assert_called_once()
        self.assertEqual(blocked.exception.outcome()["reason"], "audit_provenance_unverified")

    def test_incomplete_launch_can_never_start_verification(self):
        with patch("studio_review_handoff.run") as runner:
            with self.assertRaises(ReviewBlocked) as blocked:
                review_handoff(self.repo, None, None, self.capsule["capsule"],
                               self.capsule["capsule_sha256"], PIN, self.audit)
        runner.assert_not_called()
        self.assertEqual(blocked.exception.outcome()["missing_evidence"], ["packet", "work_order"])
        self.assertEqual(self.audit.verify()["records"], 0)

    def test_cli_declares_all_missing_files_and_does_not_create_an_audit(self):
        private = self.root / "private-input-location"
        tool = Path(__file__).resolve().parents[1] / "studio_review_handoff.py"
        result = subprocess.run(
            [sys.executable, str(tool), str(private / "packet"), str(private / "order"), str(private / "capsule"),
             "--repo", str(self.repo), "--ledger", str(self.root / "not-started.sqlite"),
             "--approved-capsule-digest", self.capsule["capsule_sha256"], "--review-policy-digest", PIN],
            check=False, text=True, capture_output=True, timeout=20, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(result.returncode, 1, result.stderr)
        outcome = json.loads(result.stdout)
        self.assertEqual(outcome["reason"], "missing_review_evidence")
        self.assertEqual(outcome["missing_evidence"], ["packet", "work_order", "capsule"])
        self.assertFalse(outcome["authorized"])
        self.assertNotIn(str(private), result.stdout + result.stderr)
        self.assertFalse((self.root / "not-started.sqlite").exists())

    def test_history_checks_trusted_tail_exact_scope_and_reuse_period(self):
        with patch("studio_review_handoff.run", return_value=self.runner_result()) as runner:
            outcome = self.result()
            audit = outcome["audit"]
            params = {key: audit["receipt"][key]
                      for key in ("request_id", "subject_sha256", "candidate_sha256", "capsule_sha256")}
            params.update(trusted_audit_tail=audit["audit_chain_sha256"], now=audit["audit_recorded_at"])
            summary = review_history(self.audit, **params)
            self.assertEqual(summary["receipt_sha256"], audit["receipt_sha256"])
            self.assertEqual(summary["usage"], "historical_reference_only")
            self.assertFalse(summary["authorized"])
            self.assertNotIn("verification", summary)
            for field, value, code in (
                ("request_id", "0" * 64, "missing_run_history"),
                ("trusted_audit_tail", "0" * 64, "unverified_history_provenance"),
                ("trusted_audit_tail", None, "missing_memory_evidence"),
                ("candidate_sha256", "0" * 64, "history_scope_mismatch"),
                ("now", params["now"] + HISTORY_REUSE_SECONDS, "history_outside_reuse_window"),
            ):
                with self.assertRaisesRegex(MemoryBlocked, code):
                    review_history(self.audit, **{**params, field: value})
        runner.assert_called_once()
        self.assertEqual(self.audit.verify()["records"], 1)

    def test_finished_run_cannot_be_changed_or_deleted_normally(self):
        with patch("studio_review_handoff.run", return_value=self.runner_result()):
            self.result()
        for sql in ("UPDATE bound_review_runs SET result='{}'", "DELETE FROM bound_review_runs"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.audit.db.execute(sql)


if __name__ == "__main__":
    unittest.main()
