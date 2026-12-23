import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_builder_dispatch import DispatchBlocked, dispatch
from studio_builder_handoff import bounded_git, prepare_builder
from studio_offline_builder import CRITERIA, GOAL, OfflineBuilder, TARGET
from studio_work_order import draft
from task_io import Action, Grant, Source, TaskIO


class StudioBuilderDispatchTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.repo = self.root / "source"
        self.repo.mkdir()
        self.jobs = self.root / "jobs"
        bounded_git(self.repo, "init", "--quiet")
        bounded_git(self.repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
        bounded_git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "--allow-empty", "-qm", "base")
        request = normalize("Offline builder verification", "New feature", GOAL, "\n".join(CRITERIA))
        self.packet = run_studio(self.root / "ledger", request, langgraph=True)
        self.scope = draft(self.repo, self.packet, fingerprint(self.packet), [TARGET], ttl=120)
        self.child = prepare_builder(self.repo, self.packet, self.scope["work_order"],
                                     self.scope["work_order_sha256"], [TARGET])

    def run_dispatch(self, adapter, *, order_digest=None, contract_digest=None, background_notice=None):
        return dispatch(self.repo, self.jobs, self.packet, self.scope["work_order"],
                        self.scope["work_order_sha256"] if order_digest is None else order_digest,
                        self.child["contract"],
                        self.child["contract_sha256"] if contract_digest is None else contract_digest,
                        adapter, background_notice=background_notice)

    def test_dispatch_receives_only_projected_context_and_stages_generated_bytes_once(self):
        offline = OfflineBuilder()
        worker = Mock(adapter_id=offline.adapter_id)
        worker.propose.side_effect = offline.propose
        with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
            first = self.run_dispatch(worker)
            second = self.run_dispatch(worker)

        worker.propose.assert_called_once()
        request = worker.propose.call_args.args[0]
        self.assertEqual(set(request), {"context", "dispatch_id"})
        self.assertNotIn(str(self.repo), json.dumps(request))
        self.assertNotIn(self.scope["work_order_sha256"], json.dumps(request))
        self.assertNotIn(self.child["contract_sha256"], json.dumps(request))
        self.assertFalse(request["context"]["authority"]["tool_execution_authorized"])
        self.assertEqual(first["receipt"]["status"],
                         "local_candidate_ready_for_independent_verification")
        self.assertFalse(first["adapter_output_reused"])
        self.assertTrue(second["adapter_output_reused"])
        self.assertTrue(second["reused_staged_candidate"])
        self.assertEqual(first["dispatch_sha256"], second["dispatch_sha256"])
        self.assertFalse(first["receipt"]["tests_ran"])
        self.assertFalse(first["release_authorized"])
        self.assertEqual(bounded_git(self.repo, "status", "--porcelain"), b"")

        # Separate verifier for the known, fixed local recipe; dispatch never runs candidate code.
        generated = bounded_git(second["candidate_path"], "show", f":{TARGET}")
        isolated = {}
        exec(compile(generated, TARGET, "exec"), isolated)
        self.assertEqual(isolated["outstanding"]([{"id": "1", "status": "missing"},
                                                  {"id": "2", "status": "passed"},
                                                  {"id": "3", "status": "failed"}]), ["1", "3"])
        self.assertEqual(isolated["outstanding"]([]), [])

    def test_bad_pins_or_stale_checkout_are_rejected_before_worker_call(self):
        worker = Mock(adapter_id="offline_test")
        with self.assertRaisesRegex(DispatchBlocked, "child_contract_unverified"):
            self.run_dispatch(worker, contract_digest="0" * 64)
        with self.assertRaisesRegex(DispatchBlocked, "parent_or_checkout_unverified"):
            self.run_dispatch(worker, order_digest="0" * 64)
        (self.repo / "untracked").write_text("scope drift")
        with self.assertRaisesRegex(DispatchBlocked, "parent_or_checkout_unverified"):
            self.run_dispatch(worker)
        worker.propose.assert_not_called()
        self.assertFalse(self.jobs.exists())

    def test_out_of_scope_patch_is_terminal_and_cannot_stage_or_redispatch(self):
        offline = OfflineBuilder()
        worker = Mock(adapter_id="wrong_path_test")
        worker.propose.side_effect = lambda r: offline.propose(r).replace(TARGET.encode(), b"orchestrator/other.py")
        with self.assertRaisesRegex(DispatchBlocked, "adapter_returned_out_of_scope_patch"):
            self.run_dispatch(worker)
        with self.assertRaisesRegex(DispatchBlocked, "adapter_output_previously_rejected"):
            self.run_dispatch(worker)
        worker.propose.assert_called_once()
        self.assertFalse((self.jobs / "candidates").exists())

    def test_unknown_outcome_never_redispatches_or_switches_adapter(self):
        worker = Mock(adapter_id="unknown_outcome_test")
        worker.propose.side_effect = TimeoutError("synthetic test timeout")
        for _ in range(2):
            with self.assertRaisesRegex(DispatchBlocked, "adapter_outcome_unknown"):
                self.run_dispatch(worker)
        worker.propose.assert_called_once()
        with self.assertRaisesRegex(DispatchBlocked, "adapter_or_plan_changed"):
            self.run_dispatch(OfflineBuilder())
        self.assertFalse((self.jobs / "candidates").exists())

    def test_corrupted_recorded_patch_fails_without_readapting(self):
        offline = OfflineBuilder()
        worker = Mock(adapter_id=offline.adapter_id)
        worker.propose.side_effect = offline.propose
        self.run_dispatch(worker)
        with sqlite3.connect(self.jobs / "dispatch.sqlite") as db:
            db.execute("DROP TRIGGER builder_dispatch_v1_update")
            db.execute("UPDATE builder_dispatch_v1 SET patch=?", (b"changed",))
        with self.assertRaisesRegex(DispatchBlocked, "recorded_patch_unverified"):
            self.run_dispatch(worker)
        worker.propose.assert_called_once()


    def test_coding_with_connected_gmail_ignores_urgent_alert_before_any_access(self):
        gmail, memory, notifications = Mock(), Mock(), Mock()
        connected = {Grant(Source.GMAIL, Action.READ, "example-mail"): gmail,
                     Grant(Source.GMAIL, Action.RETAIN, "task-memory"): memory,
                     Grant(Source.GMAIL, Action.NOTIFY, "private-room"): notifications}

        def with_connected_gmail(**kwargs):
            return TaskIO(**{**kwargs, "handlers": {**kwargs["handlers"], **connected}})

        alert = (Source.GMAIL, "example-mail", {"urgency": "critical", "subject": "private fixture alert"})
        worker = Mock(adapter_id=OfflineBuilder().adapter_id)
        worker.propose.side_effect = OfflineBuilder().propose
        with patch("studio_builder_dispatch.TaskIO", side_effect=with_connected_gmail):
            self.run_dispatch(worker, background_notice=alert)
            second = self.run_dispatch(worker, background_notice=alert)

        gmail.assert_not_called()
        memory.assert_not_called()
        notifications.assert_not_called()
        worker.propose.assert_called_once()
        self.assertNotIn(alert[2]["subject"], json.dumps(worker.propose.call_args.args))
        self.assertTrue(second["reused_staged_candidate"])
        with sqlite3.connect(self.jobs / "dispatch.sqlite") as db:
            self.assertEqual(db.execute("SELECT source,action,reason FROM task_io_denials_v1").fetchall(),
                             [("gmail", "read", "scope_missing")])
            self.assertNotIn(alert[2]["subject"], "\n".join(db.iterdump()))
