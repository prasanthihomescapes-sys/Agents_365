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
from engineering_roles import LEGACY_VERSION, ROLE_SETS, VERSION, normalize
from engineering_studio import run_studio, sample_brief
from studio_run_status import status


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
