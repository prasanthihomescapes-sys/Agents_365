import io
import json
import socket
import tempfile
import unittest
from pathlib import Path
from core import Contract, Orchestrator, Registry
from gateway import (
    AdapterDependencyUnavailable,
    AdapterFailure,
    ProcessAdapter,
    STDERR_ERROR_LIMIT,
    _parse_worker_error,
)
from signal_bus import Client

SCHEMA = {"type": "object", "properties": {"value": {"type": "integer"}}, "required": ["value"], "additionalProperties": False}


def _port_closed(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        return sock.connect_ex(("127.0.0.1", port)) != 0
    finally:
        sock.close()


class WorkerErrorTests(unittest.TestCase):
    def test_parse_worker_error_allowlist_and_bounds(self):
        valid = io.BytesIO(json.dumps({"error_code": "ollama_unreachable", "retryable": False}).encode("utf-8"))
        self.assertEqual(_parse_worker_error(valid), ("ollama_unreachable", False))

        retryable = io.BytesIO(json.dumps({"error_code": "ollama_timeout", "retryable": True}).encode("utf-8"))
        self.assertEqual(_parse_worker_error(retryable), ("ollama_timeout", True))

        invalid_cases = [
            b"",
            b"Traceback (most recent call last): secret transcript",
            b'{"error_code":"unknown_code","retryable":false}',
            b'{"error_code":"ollama_unreachable","retryable":false,"extra":"leak"}',
            b'{"error_code":"ollama_unreachable","retryable":0}',
            b'{"error_code":"ollama_unreachable"}',
            b" " * (STDERR_ERROR_LIMIT + 10),
        ]
        for raw in invalid_cases:
            with self.subTest(raw=raw[:40]):
                self.assertEqual(_parse_worker_error(io.BytesIO(raw)), (None, True))

    def test_live_executive_operations_fails_fast_when_ollama_unreachable(self):
        if not _port_closed(11434):
            self.skipTest("Port 11434 is open in this environment")
        sentinel = "CONFIDENTIAL_TRANSCRIPT_SENTINEL_9981"
        with tempfile.TemporaryDirectory() as root:
            client = Client(root, "diag", "enterprise")
            try:
                task_id = client.publish(
                    "business",
                    "live",
                    "occ-1",
                    "executive.meeting",
                    {"transcript": f"Maya: {sentinel}", "demo": False, "as_of": "2026-01-02"},
                )
                o = client.domains["business"]
                self.assertEqual(o.run_one(), task_id)
                task = o.get(task_id)
                self.assertEqual(task["status"], "failed")
                self.assertEqual(task["attempts"], 1)
                self.assertEqual(task["error"], "ollama_unreachable")
                self.assertIsNone(task["output"])
                evaluation = json.loads(task["evaluation"])
                self.assertEqual(evaluation, {"passed": False, "score": 0, "error": "ollama_unreachable"})

                grades = [dict(r) for r in o.db.execute("SELECT * FROM attempt_grades WHERE task_id=?", (task_id,))]
                self.assertEqual(len(grades), 1)
                self.assertEqual(json.loads(grades[0]["result"])["error"], "ollama_unreachable")

                events = [dict(r) for r in o.db.execute("SELECT event, details FROM events WHERE event='execution'")]
                self.assertEqual(len(events), 1)
                details = json.loads(events[0]["details"])
                self.assertEqual(details["status"], "failed")
                self.assertEqual(details["error"], "ollama_unreachable")

                # No second attempt is queued.
                self.assertIsNone(o.run_one())

                # Verify telemetry privacy: no transcript or raw stderr leaked.
                serialized = json.dumps({"task_error": task["error"], "evaluation": task["evaluation"], "grades": grades, "events": events})
                self.assertNotIn(sentinel, serialized)
                self.assertNotIn("Traceback", serialized)
            finally:
                client.close()

    def test_worker_crash_with_arbitrary_stderr_records_worker_failed(self):
        with tempfile.TemporaryDirectory() as d:
            reg = Registry()
            # Invalid payload for life-management causes worker crash with traceback on stderr.
            reg.register(
                Contract("crash", "1", ("test",), SCHEMA, SCHEMA, "1", "exact"),
                ProcessAdapter("life-management", 10),
                lambda p, o: {"passed": True},
            )
            o = Orchestrator(Path(d) / "state.db", "client-a", reg)
            try:
                task_id = o.submit("test", {"value": 1}, "crash-1")
                o.run_one()
                task = o.get(task_id)
                self.assertEqual(task["status"], "queued")
                self.assertEqual(task["attempts"], 1)
                self.assertEqual(task["error"], "worker_failed")
                self.assertEqual(json.loads(task["evaluation"])["error"], "worker_failed")
                self.assertNotIn("Traceback", task["error"])
                self.assertNotIn("KeyError", task["error"])
            finally:
                o.db.close()

    def test_retryable_vs_non_retryable_and_unlisted_error_code(self):
        with tempfile.TemporaryDirectory() as d:
            reg = Registry()
            calls = []

            def timeout_handler(p):
                calls.append("timeout")
                raise AdapterFailure("timed out", error_code="ollama_timeout", retryable=True)

            def dep_handler(p):
                calls.append("dep")
                raise AdapterDependencyUnavailable("down", error_code="ollama_unreachable")

            def unlisted_handler(p):
                calls.append("unlisted")
                raise AdapterFailure("raw secret", error_code="not_allowlisted_secret", retryable=True)

            reg.register(Contract("t", "1", ("timeout",), SCHEMA, SCHEMA, "1", "exact"), timeout_handler, lambda p, o: {"passed": True})
            reg.register(Contract("d", "1", ("dep",), SCHEMA, SCHEMA, "1", "exact"), dep_handler, lambda p, o: {"passed": True})
            reg.register(Contract("u", "1", ("unlisted",), SCHEMA, SCHEMA, "1", "exact"), unlisted_handler, lambda p, o: {"passed": True})
            o = Orchestrator(Path(d) / "state.db", "client-a", reg)
            try:
                t_timeout = o.submit("timeout", {"value": 1}, "k1")
                o.run_one()
                self.assertEqual(o.get(t_timeout)["status"], "queued")
                self.assertEqual(o.get(t_timeout)["error"], "ollama_timeout")
                o.run_one()
                self.assertEqual(o.get(t_timeout)["status"], "failed")
                self.assertEqual(o.get(t_timeout)["attempts"], 2)

                t_dep = o.submit("dep", {"value": 2}, "k2")
                o.run_one()
                self.assertEqual(o.get(t_dep)["status"], "failed")
                self.assertEqual(o.get(t_dep)["attempts"], 1)
                self.assertEqual(o.get(t_dep)["error"], "ollama_unreachable")

                t_unlisted = o.submit("unlisted", {"value": 3}, "k3")
                o.run_one()
                self.assertEqual(o.get(t_unlisted)["error"], "AdapterFailure")
                self.assertNotIn("not_allowlisted_secret", o.get(t_unlisted)["error"])
            finally:
                o.db.close()


if __name__ == "__main__":
    unittest.main()
