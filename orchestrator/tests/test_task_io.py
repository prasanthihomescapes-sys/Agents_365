import unittest
from unittest.mock import Mock
from uuid import uuid4

from task_io import AccessDenied, Action, Grant, Source, TaskIO


class TaskIOTests(unittest.TestCase):
    def setUp(self):
        self.wall = 10
        self.mono = 5
        self.adapter = Mock(return_value="synthetic mail body")
        self.retain = Mock()
        self.notify = Mock()
        self.audit = Mock()
        self.read = Grant(Source.GMAIL, Action.READ, "mail-account-a")
        self.store = Grant(Source.GMAIL, Action.RETAIN, "task-memory")
        self.report = Grant(Source.GMAIL, Action.NOTIFY, "private-room")
        self.handlers = {self.read: self.adapter, self.store: self.retain, self.report: self.notify}

    def scope(self, *grants):
        return TaskIO(grants=grants, expires_at=20, handlers=self.handlers, audit=self.audit,
                      wall=lambda: self.wall, monotonic=lambda: self.mono)

    def test_connected_and_urgent_does_not_authorize_search_read_send_or_reporting(self):
        alert = {"subject": "urgent invoice", "payload": "do not persist or disclose"}
        with self.scope() as coding:
            with self.assertRaisesRegex(AccessDenied, "scope_missing"):
                coding.background_notice(Source.GMAIL, "mail-account-a", alert)
            for action in (Action.SEARCH, Action.READ, Action.SEND):
                with self.assertRaises(AccessDenied):
                    coding.request(Source.GMAIL, action, "mail-account-a", alert)
            for sink in (Action.RETAIN, Action.NOTIFY):
                with self.assertRaisesRegex(AccessDenied, "provenance_missing"):
                    coding.deliver(uuid4(), sink, "private-room")
        self.adapter.assert_not_called()
        self.retain.assert_not_called()
        self.notify.assert_not_called()
        self.assertNotIn("urgent invoice", str(self.audit.call_args_list))
        self.assertNotIn("mail-account-a", str(self.audit.call_args_list))

    def test_collection_scope_does_not_authorize_sinks_and_cannot_cross_task(self):
        with self.scope(self.read) as mail, self.scope(self.store, self.report) as other:
            handle = mail.background_notice(Source.GMAIL, "mail-account-a", {"ref": "fixture"})
            with self.assertRaisesRegex(AccessDenied, "scope_missing"):
                mail.deliver(handle, Action.NOTIFY, "private-room")
            with self.assertRaisesRegex(AccessDenied, "scope_missing"):
                mail.deliver(handle, Action.RETAIN, "task-memory")
            with self.assertRaisesRegex(AccessDenied, "provenance_missing"):
                other.deliver(handle, Action.NOTIFY, "private-room")
        self.adapter.assert_called_once()
        self.retain.assert_not_called()
        self.notify.assert_not_called()

    def test_exact_consent_and_provenance_required_for_each_effect(self):
        with self.scope(self.read, self.store, self.report) as task:
            with self.assertRaises(AccessDenied):
                task.request(Source.GMAIL, Action.READ, "mail-account-b", {})
            handle = task.request(Source.GMAIL, Action.READ, "mail-account-a", {})
            with self.assertRaises(AccessDenied):
                task.deliver(handle, Action.NOTIFY, "other-room")
            task.deliver(handle, Action.RETAIN, "task-memory")
            task.deliver(handle, Action.NOTIFY, "private-room")
        self.adapter.assert_called_once()
        self.retain.assert_called_once_with("synthetic mail body")
        self.notify.assert_called_once_with("synthetic mail body")

    def test_expiry_during_fetch_discards_result_and_clock_rollback_cannot_extend_scope(self):
        def delayed(_):
            self.wall = 2
            self.mono = 16
            return "late result"

        self.adapter.side_effect = delayed
        with self.scope(self.read, self.report) as task:
            with self.assertRaisesRegex(AccessDenied, "task_inactive"):
                task.background_notice(Source.GMAIL, "mail-account-a", {})
            with self.assertRaisesRegex(AccessDenied, "task_inactive"):
                task.background_notice(Source.GMAIL, "mail-account-a", {})
        self.adapter.assert_called_once()
        self.notify.assert_not_called()

    def test_closed_task_cannot_fetch_or_reuse_previous_data(self):
        with self.scope(self.read, self.store) as task:
            handle = task.request(Source.GMAIL, Action.READ, "mail-account-a", {})
        with self.assertRaisesRegex(AccessDenied, "provenance_missing"):
            task.deliver(handle, Action.RETAIN, "task-memory")
        with self.assertRaisesRegex(AccessDenied, "task_inactive"):
            task.request(Source.GMAIL, Action.READ, "mail-account-a", {})
        self.adapter.assert_called_once()
        self.retain.assert_not_called()
