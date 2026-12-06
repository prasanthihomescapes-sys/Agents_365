from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from agent_harness.a2a import request
from agent_harness.okf import concept
from agent_harness.policy import Blocked, LocalGrant
from agent_harness.runtime import MetadataInspector
from agent_harness.transaction import SKILL_VERSION, Journal, TaskBinding


class TransactionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "journal.db"
        self.journal = Journal(self.path)
        self.knowledge = concept("Reference", "Fixture", "Task-selected text.")
        self.pin = sha256(self.knowledge).hexdigest()
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        lease = LocalGrant("agent", "tenant", "task", "inspect-knowledge", self.pin,
                           self.now + timedelta(seconds=120))
        self.binding = TaskBinding(lease, SKILL_VERSION, "1" * 64)
        self.wire = request("message", "task", "inspect-knowledge", self.pin)
        self.source = Mock()
        self.source.read.return_value = self.knowledge

    def run_task(self, journal=None, **changes):
        return (journal or self.journal).dispatch(**({
            "wire": self.wire, "version": "1.0", "principal": "agent", "tenant": "tenant",
            "binding": self.binding, "source": self.source, "adapter": MetadataInspector(),
            "clock": lambda: self.now,
        } | changes))

    def test_reopen_replay_does_not_load_context_again(self):
        first = self.run_task()
        self.assertEqual(self.run_task(Journal(self.path)), first)
        result = json.loads(first)["message"]["parts"][0]["data"]
        self.assertEqual(result["skillVersion"], SKILL_VERSION)
        self.assertEqual(result["planningSha256"], "1" * 64)
        self.source.read.assert_called_once_with(tenant="tenant", task="task", sha256=self.pin)

    def test_wrong_scope_version_and_expired_replay_do_not_load_context(self):
        for change in [{"principal": "intruder"}, {"tenant": "other"},
                       {"binding": replace(self.binding, skill_version="inspect-knowledge@2")}]:
            with self.subTest(change=change), self.assertRaises(Blocked):
                self.run_task(**change)
        self.source.read.assert_not_called()
        self.run_task()
        with self.assertRaisesRegex(Blocked, "invalid_lease_window"):
            self.run_task(clock=lambda: self.binding.lease.expires_at)
        self.source.read.assert_called_once()

    def test_same_key_changed_planning_digest_fails_before_context(self):
        self.run_task()
        with self.assertRaisesRegex(Blocked, "idempotency_conflict"):
            self.run_task(binding=replace(self.binding, planning_sha256="2" * 64))
        self.source.read.assert_called_once()

    def test_expiry_rolls_back_and_allows_a_valid_retry(self):
        expires = self.binding.lease.expires_at
        calls = iter([self.now, self.now, self.now, expires])
        with self.assertRaisesRegex(Blocked, "invalid_lease_window"):
            self.run_task(clock=lambda: next(calls))
        self.assertTrue(self.run_task())
        self.assertEqual(self.source.read.call_count, 2)

    def test_concurrent_retries_commit_one_receipt(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.run_task(), range(2)))
        self.assertEqual(results[0], results[1])
        self.source.read.assert_called_once()
