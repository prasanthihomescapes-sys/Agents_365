from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from studio_qa_retry import finish, history, marker, reserve
from studio_verification_runner import failure_fingerprint


class RetryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "outbox"
        self.root.mkdir(mode=0o700)
        self.scope = (self.root, Path(temp.name) / "source", "a" * 64)

    def fail(self, case, output):
        attempt = reserve(*self.scope)
        result = {"status": "verification_failed", "test_suite_passed": False,
                  "output_sha256": output * 64, "failure_sha256": failure_fingerprint(case)}
        handoff = {"status": "independent_qa_failed", "steps": {"operations": {"outcome": "reconciled"}}}
        finish(*self.scope, attempt, result=result, handoff=handoff)

    def test_repeat_check_stops_across_fresh_reads_even_when_log_hash_changes(self):
        case = b"FAIL: test_acceptance (test_studio.Workflow.test_acceptance)"
        self.fail(case + b"\nRan tests in 2.00s", "b")
        self.assertEqual(history(*self.scope), {"next": 2})
        self.fail(case + b"\nRan tests in 3.00s", "c")
        self.assertIn("failed twice", history(*self.scope)["blocked"])
        self.assertEqual(history(*self.scope)["output_sha256"], "c" * 64)
        with self.assertRaises(ValueError):
            reserve(*self.scope)
        self.assertFalse((self.root / marker(self.scope[2], 3, "start")).exists())

    def test_distinct_failures_and_unavailable_have_separate_limits(self):
        for i in range(3):
            self.fail(f"ERROR: test_case_{i} (test_studio.Workflow.test_case_{i})".encode(), "d")
        self.assertIn("Three independent", history(*self.scope)["blocked"])

        other = (*self.scope[:2], "b" * 64)
        for _ in range(2):
            finish(*other, reserve(*other), unavailable=True)
        self.assertIn("unavailable twice", history(*other)["blocked"])

    def test_concurrent_reservations_unknown_outcome_and_missing_record_fail_closed(self):
        def claim():
            try:
                return reserve(*self.scope)
            except (ValueError, FileExistsError):
                return None
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(list(pool.map(lambda _: claim(), range(3))).count(1), 1)
        self.assertIn("no verified outcome", history(*self.scope)["blocked"])
        with self.assertRaises(ValueError):
            finish(*self.scope, 1, result={}, handoff={})
        finish(*self.scope, 1, unavailable=True)
        (self.root / marker(self.scope[2], 1, "start")).unlink()
        with self.assertRaisesRegex(ValueError, "missing reservation"):
            reserve(*self.scope)

    def test_passing_attempt_cannot_be_replayed_as_approval(self):
        attempt = reserve(*self.scope)
        finish(*self.scope, attempt, result={"test_suite_passed": True},
               handoff={"status": "ready_for_human_review", "steps": {"operations": {"outcome": "reconciled"}}})
        self.assertEqual(list(history(*self.scope)), ["blocked"])
        with self.assertRaises(ValueError):
            reserve(*self.scope)
