import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from core import Orchestrator, fingerprint
from evals.gates import ExecutionGate
from engineering_roles import LEGACY_VERSION, ROLE_SETS, VERSION, normalize
from engineering_studio import evidence, run_studio, sample_brief
from studio_run_status import recovery_report, status


class RunStatusTests(unittest.TestCase):
    def setUp(self):
        self.scratch = TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.request = normalize("private-test-value", "Maintenance", "synthetic", "one criterion")
        self.job = fingerprint([VERSION, self.request, False])
        self.path = self.root / self.job / "studio.sqlite"

    def pending(self):
        with patch.object(Orchestrator, "run_one", return_value=None):
            run_studio(self.root, self.request)

    def update(self, sql, *args):
        with sqlite3.connect(self.path) as db:
            db.execute(sql, args)

    def test_exact_completed_job_and_legacy_roster(self):
        for version in (VERSION, LEGACY_VERSION):
            packet = run_studio(self.root, self.request, version=version)
            check = status(self.root, packet["job_id"])
            self.assertEqual(check["status"], "roles_verified")
            self.assertEqual(check["verified_roles"], list(ROLE_SETS[version]))
            self.assertFalse(check["release_authorized"])
            self.assertNotIn(self.request["name"], json.dumps(check))

    def test_known_sample_uses_same_verified_lineage(self):
        packet = run_studio(self.root, sample_brief(), sample=True)
        self.assertEqual(status(self.root, packet["job_id"])["status"], "roles_verified")

    def test_missing_is_explicit_and_does_not_create_job(self):
        self.assertEqual(status(self.root, self.job)["reason"], "job_database_missing")
        self.assertFalse(self.path.parent.exists())
        self.assertEqual(status(self.root, "../unknown")["reason"], "invalid_job_id")

    def test_queued_running_expired_and_failed_are_distinct(self):
        self.pending()
        self.assertEqual(status(self.root, self.job)["status"], "queued")
        self.update("UPDATE tasks SET status='running', lease='fixture', attempts=1, expires=?", time.time() + 60)
        self.assertEqual(status(self.root, self.job)["status"], "running")
        self.update("UPDATE tasks SET expires=0")
        self.assertEqual(status(self.root, self.job)["status"], "interrupted")
        for state in ("failed", "blocked"):
            self.update("UPDATE tasks SET status=?,error='private-test-value'", state)
            check = status(self.root, self.job)
            self.assertEqual(check["status"], state)
            self.assertEqual(check["active_role"], "requirements")
            self.assertNotIn("private-test-value", json.dumps(check))

    def test_missing_next_role_keeps_verified_prefix(self):
        original = Orchestrator.submit

        def stop_after_first_role(instance, kind, *args, **kwargs):
            if kind != "studio.requirements":
                raise RuntimeError("fixture interruption")
            return original(instance, kind, *args, **kwargs)

        with patch.object(Orchestrator, "submit", stop_after_first_role):
            with self.assertRaisesRegex(RuntimeError, "fixture interruption"):
                run_studio(self.root, self.request)
        check = status(self.root, self.job)
        self.assertEqual(check["status"], "waiting_for_evidence")
        self.assertEqual(check["verified_roles"], ["requirements"])
        self.assertEqual(check["active_role"], "delivery")

    def test_review_without_seal_is_not_completion(self):
        self.pending()
        self.update("UPDATE tasks SET status='review'")
        self.assertEqual(status(self.root, self.job)["reason"], "role_receipt_missing")

    def test_tampered_persisted_grade_cannot_report_success(self):
        run_studio(self.root, self.request)
        self.update("DROP TRIGGER grade_no_update")
        self.update("UPDATE attempt_grades SET result='{}'")
        check = status(self.root, self.job)
        self.assertEqual(check["status"], "unverifiable")
        self.assertEqual(check["verified_roles"], [])
        self.assertFalse(check["release_authorized"])

    def test_relocated_valid_state_is_not_evidence_for_a_different_job(self):
        run_studio(self.root, self.request)
        other = "a" * 64
        self.path.parent.rename(self.root / other)
        self.assertEqual(status(self.root, other)["status"], "unverifiable")

    def test_rejects_symlinked_job_directory(self):
        target = self.root / "unrelated"
        target.mkdir()
        self.path.parent.symlink_to(target, target_is_directory=True)
        self.assertEqual(status(self.root, self.job)["reason"], "unsafe_job_storage")


    def interrupted(self, *, completed=False):
        class WorkerLost(BaseException):
            pass

        original = ExecutionGate.execute

        def stop_second_role(gate, step, *args, **kwargs):
            if gate.plan["task"] != 2:
                return original(gate, step, *args, **kwargs)
            if completed:
                original(gate, step, *args, **kwargs)
            else:
                gate.emit(step, "started")
            raise WorkerLost()

        with patch.object(ExecutionGate, "execute", stop_second_role):
            with self.assertRaises(WorkerLost):
                run_studio(self.root, self.request)
        self.update("UPDATE tasks SET expires=0 WHERE id=2")

    def unsealed_draft(self):
        def stop_before_second_seal(control, role, *args):
            if role == "delivery":
                raise RuntimeError("fixture interruption")
            return evidence(control, role, *args)

        with patch("engineering_studio.evidence", stop_before_second_seal):
            with self.assertRaisesRegex(RuntimeError, "fixture interruption"):
                run_studio(self.root, self.request)

    def test_recovery_distinguishes_never_observed_queue_and_active_lease(self):
        report = recovery_report(self.root, self.job)
        self.assertEqual(report["recovery"]["missing_evidence"], ["job_database_missing"])
        self.assertFalse(self.path.parent.exists())
        self.pending()
        self.assertEqual(recovery_report(self.root, self.job)["recovery"]["disposition"], "observe_existing_queue")
        self.update("UPDATE tasks SET status='running', lease='fixture', attempts=1, expires=?", time.time() + 60)
        self.assertEqual(recovery_report(self.root, self.job)["recovery"]["disposition"], "observe_active_lease")
        self.update("UPDATE tasks SET expires=0")
        after = recovery_report(self.root, self.job)["recovery"]
        self.assertEqual(after["disposition"], "hold_for_missing_evidence")
        self.assertIn("attempt_plan", after["missing_evidence"])
        self.assertFalse(after["retry_authorized"])

    def test_expired_lease_with_started_operation_holds_for_reconciliation(self):
        self.interrupted()
        result = recovery_report(self.root, self.job)
        hold = result["recovery"]
        self.assertEqual(result["status"], "interrupted")
        self.assertEqual(hold["last_verified_role"], "requirements")
        self.assertEqual(hold["verified_operation_phases"], ["started"])
        self.assertIn("operation_completion_not_recorded", hold["missing_evidence"])
        self.assertEqual(hold["disposition"], "hold_for_reconciliation")
        self.assertFalse(hold["resume_authorized"])
        self.assertFalse(hold["dispatch_authorized"])

    def test_completed_operation_is_not_a_durable_role_outcome(self):
        self.interrupted(completed=True)
        hold = recovery_report(self.root, self.job)["recovery"]
        self.assertEqual(hold["verified_operation_phases"], ["started", "completed"])
        self.assertIn("durable_role_outcome", hold["missing_evidence"])
        self.assertEqual(hold["disposition"], "hold_for_reconciliation")
        self.assertFalse(hold["retry_authorized"])

    def test_changed_trace_does_not_count_as_verified_operation(self):
        self.interrupted()
        self.update("UPDATE events SET details=json_set(details, '$.agent_identity', 'changed') "
                    "WHERE event='operation' AND json_extract(details,'$.task')=2")
        hold = recovery_report(self.root, self.job)["recovery"]
        self.assertEqual(hold["disposition"], "hold_for_inconsistent_evidence")
        self.assertEqual(hold["verified_operation_phases"], [])
        self.assertEqual(hold["last_verified_role"], "requirements")

    def test_unsealed_verified_draft_is_only_a_manual_review_candidate(self):
        self.unsealed_draft()
        result = recovery_report(self.root, self.job)
        hold = result["recovery"]
        self.assertEqual(result["status"], "unverified")
        self.assertEqual(result["verified_roles"], ["requirements"])
        self.assertEqual(hold["disposition"], "manual_review_of_unsealed_draft")
        self.assertEqual(hold["missing_evidence"], ["sealed_role_receipt"])
        self.assertFalse(result["release_authorized"])
        self.assertFalse(hold["resume_authorized"])

    def test_recovery_cli_never_changes_ledger_or_exposes_raw_records(self):
        self.interrupted()
        before = self.path.read_bytes()
        script = Path(__file__).resolve().parents[1] / "studio_run_status.py"
        cp = subprocess.run([sys.executable, str(script), "--root", str(self.root), "--job", self.job, "--recovery"],
                            text=True, capture_output=True, timeout=20, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(cp.returncode, 2, cp.stderr)
        self.assertEqual(json.loads(cp.stdout)["recovery"]["disposition"], "hold_for_reconciliation")
        for value in (self.job, str(self.root), self.request["name"]):
            self.assertNotIn(value, cp.stdout + cp.stderr)
        self.assertEqual(self.path.read_bytes(), before)

    def test_operator_cli_success_missing_and_no_task_writes(self):
        run_studio(self.root, self.request)
        before = self.path.read_bytes()
        script = Path(__file__).resolve().parents[1] / "studio_run_status.py"
        for job, code in ((self.job, 0), ("b" * 64, 2)):
            cp = subprocess.run([sys.executable, str(script), "--root", str(self.root), "--job", job],
                                text=True, capture_output=True, timeout=20, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            self.assertEqual(cp.returncode, code, cp.stderr)
            self.assertFalse(json.loads(cp.stdout)["release_authorized"])
            self.assertNotIn(str(self.root), cp.stdout + cp.stderr)
        self.assertEqual(self.path.read_bytes(), before)
