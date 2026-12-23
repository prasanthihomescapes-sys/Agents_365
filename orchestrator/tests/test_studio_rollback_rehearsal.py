import os
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from core import fingerprint
from studio_rollback_rehearsal import VERSION, RehearsalBlocked, copy_database, exercise


class RollbackRehearsalTests(unittest.TestCase):
    def setUp(self):
        self.plan = {"version": VERSION, "source_commit": "a" * 40, "source_tree": "b" * 40,
                     "candidate_snapshot_sha256": "c" * 64, "review_receipt_sha256": "d" * 64}
        self.pin = fingerprint(self.plan)

    def run_case(self, scenario="failed_before_acceptance"):
        return exercise(self.plan, self.pin, scenario)

    def test_pre_acceptance_restores_schema_and_rows_without_replay(self):
        result = self.run_case()
        self.assertEqual(result["status"], "restored_no_pending_fixture_work")
        self.assertEqual(result["baseline_schema_sha256"], result["restored_schema_sha256"])
        self.assertEqual(result["baseline_rows_sha256"], result["restored_rows_sha256"])
        self.assertEqual(result["duplicate_actions_replayed"], 0)
        self.assertEqual(result["unreconciled_fixture_actions"], 0)
        self.assertEqual([x["phase"] for x in result["steps"]], [
            "backup_verified", "candidate_selected", "candidate_archive_verified", "baseline_restored"])

    def test_post_acceptance_archives_work_and_declares_reconciliation(self):
        result = self.run_case("failed_after_acceptance")
        self.assertEqual(result["status"], "restored_hold_for_reconciliation")
        self.assertEqual(result["unreconciled_fixture_actions"], 1)
        self.assertEqual(result["duplicate_actions_replayed"], 0)
        self.assertNotEqual(result["archived_candidate_state_sha256"],
                            self.run_case()["archived_candidate_state_sha256"])

    def test_repeated_synthetic_drills_are_deterministic_and_never_authorizing(self):
        result = self.run_case()
        self.assertEqual(result, self.run_case())
        self.assertFalse(result["live_rollback_gate_satisfied"])
        self.assertFalse(result["release_authorized"])
        self.assertFalse(result["external_effect"])

    def test_absent_plan_pin_and_changed_source_explicitly_block(self):
        with self.assertRaises(RehearsalBlocked) as stopped:
            exercise(self.plan, None, "failed_before_acceptance")
        self.assertEqual(stopped.exception.outcome()["missing_evidence"], ["independent_plan_pin"])
        changed = {**self.plan, "source_tree": "e" * 40}
        with self.assertRaisesRegex(RehearsalBlocked, "rehearsal_plan_pin_mismatch"):
            exercise(changed, self.pin, "failed_before_acceptance")

    def test_mismatched_first_backup_is_not_used(self):
        def replace(source, destination):
            copy_database(source, destination)
            if destination.name == "backup.sqlite":
                with closing(sqlite3.connect(destination)) as db, db:
                    db.execute("UPDATE queue SET status='wrong'")

        with patch("studio_rollback_rehearsal.copy_database", side_effect=replace):
            with self.assertRaisesRegex(RehearsalBlocked, "rehearsal_backup_does_not_match_baseline"):
                self.run_case()

    def test_backup_mutated_after_initial_verification_is_refused(self):
        def replace(source, destination):
            copy_database(source, destination)
            if destination.name == "candidate.sqlite":
                with closing(sqlite3.connect(source)) as db, db:
                    db.execute("UPDATE queue SET status='wrong'")

        with patch("studio_rollback_rehearsal.copy_database", side_effect=replace):
            with self.assertRaisesRegex(RehearsalBlocked, "rehearsal_backup_provenance_changed"):
                self.run_case()

    def test_wrong_restored_image_never_switches_selector_to_baseline(self):
        def replace(source, destination):
            copy_database(source, destination)
            if destination.name == "restored.sqlite":
                with closing(sqlite3.connect(destination)) as db, db:
                    db.execute("UPDATE queue SET status='wrong'")

        with patch("studio_rollback_rehearsal.copy_database", side_effect=replace):
            with patch("studio_rollback_rehearsal.os.replace", wraps=os.replace) as pointer:
                with self.assertRaisesRegex(RehearsalBlocked, "rehearsal_restored_state_mismatch"):
                    self.run_case()
        self.assertEqual(pointer.call_count, 2)

    def test_disk_failure_is_a_redacted_denial_not_a_pass(self):
        with patch("studio_rollback_rehearsal.copy_database", side_effect=OSError("private path")):
            with self.assertRaises(RehearsalBlocked) as stopped:
                self.run_case()
        self.assertEqual(stopped.exception.reason, "isolated_rehearsal_failed_no_verified_recovery")
        self.assertNotIn("private path", str(stopped.exception))
        self.assertFalse(stopped.exception.outcome()["release_authorized"])


if __name__ == "__main__":
    unittest.main()
