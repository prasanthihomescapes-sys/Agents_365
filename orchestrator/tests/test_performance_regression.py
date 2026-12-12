import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import cli
import gateway
from core import Contract, Orchestrator, Registry
from gateway import ProcessAdapter

SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}


def make_registry(handler=None):
    reg = Registry()
    fn = handler if handler is not None else (lambda p: dict(p))
    reg.register(
        Contract("worker", "1", ("test",), SCHEMA, SCHEMA, "1", "exact"),
        fn,
        lambda p, o: {"passed": p == o},
    )
    return reg


def trace_sql(conn):
    statements = []
    conn.set_trace_callback(statements.append)
    return statements


class PerformanceRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "state.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_idle_claim_zero_write_transactions(self):
        o = Orchestrator(self.db_path, "client-a", make_registry())
        try:
            sql = trace_sql(o.db)
            for _ in range(10):
                self.assertIsNone(o.claim())
            begins = [s for s in sql if "BEGIN IMMEDIATE" in s.upper()]
            self.assertEqual(begins, [], f"Idle claim() opened write transactions: {begins}")

            # Also verify non-expired running task causes zero BEGIN IMMEDIATE calls.
            t = o.submit("test", {"value": 1}, "active-1")
            claimed = o.claim()
            self.assertEqual(claimed["id"], t)
            sql.clear()
            for _ in range(10):
                self.assertIsNone(o.claim())
            begins = [s for s in sql if "BEGIN IMMEDIATE" in s.upper()]
            self.assertEqual(begins, [], f"Idle claim() with active lease opened write transactions: {begins}")
        finally:
            o.db.close()

    def test_claim_reaps_expired_leases_and_prevents_double_claim(self):
        o1 = Orchestrator(self.db_path, "client-a", make_registry())
        o2 = Orchestrator(self.db_path, "client-a", make_registry())
        try:
            t = o1.submit("test", {"value": 7}, "reap-1")
            c1 = o1.claim()
            self.assertEqual(c1["id"], t)
            self.assertIsNone(o2.claim())

            # Expire attempt 1 -> reaped to queued and claimed as attempt 2.
            o1.db.execute("UPDATE tasks SET expires=0 WHERE id=?", (t,))
            c2 = o2.claim()
            self.assertIsNotNone(c2)
            self.assertEqual(c2["id"], t)
            self.assertEqual(c2["attempts"], 2)
            self.assertNotEqual(c2["lease"], c1["lease"])

            # Expire attempt 2 -> reaped to failed, returns None.
            o1.db.execute("UPDATE tasks SET expires=0 WHERE id=?", (t,))
            self.assertIsNone(o1.claim())
            self.assertEqual(o1.get(t)["status"], "failed")

            # Subsequent idle claim opens zero write transactions.
            sql = trace_sql(o1.db)
            self.assertIsNone(o1.claim())
            begins = [s for s in sql if "BEGIN IMMEDIATE" in s.upper()]
            self.assertEqual(begins, [])
        finally:
            o1.db.close()
            o2.db.close()

    def test_run_one_executes_exactly_three_write_commits_and_durability(self):
        observed_before_handler = {}

        def handler(payload):
            # Verify from a separate connection that attempt_plans and operation(started)
            # are already committed in WAL before handler runs.
            reader = Orchestrator(self.db_path, "client-a", make_registry())
            try:
                observed_before_handler["plans"] = reader.db.execute(
                    "SELECT count(*) FROM attempt_plans"
                ).fetchone()[0]
                ops = [
                    json.loads(r["details"])
                    for r in reader.db.execute(
                        "SELECT details FROM events WHERE event='operation' ORDER BY id"
                    ).fetchall()
                ]
                observed_before_handler["ops"] = ops
            finally:
                reader.db.close()
            return dict(payload)

        o = Orchestrator(self.db_path, "client-a", make_registry(handler))
        try:
            t = o.submit("test", {"value": 42}, "commits-1")
            sql = trace_sql(o.db)
            result = o.run_one()
            self.assertEqual(result, t)
            self.assertEqual(o.get(t)["status"], "review")

            begins = [s for s in sql if "BEGIN IMMEDIATE" in s.upper()]
            self.assertEqual(
                len(begins),
                3,
                f"Expected exactly 3 BEGIN IMMEDIATE commits, got {len(begins)}: {begins}",
            )
            self.assertEqual(observed_before_handler["plans"], 1)
            self.assertEqual(len(observed_before_handler["ops"]), 1)
            self.assertEqual(observed_before_handler["ops"][0]["phase"], "started")

            # Verify no duplicate started event and completed event recorded in final commit.
            all_ops = [
                json.loads(r["details"])["phase"]
                for r in o.db.execute(
                    "SELECT details FROM events WHERE event='operation' ORDER BY id"
                ).fetchall()
            ]
            self.assertEqual(all_ops, ["started", "completed"])
        finally:
            o.db.close()

    def test_run_one_failure_executes_exactly_three_write_commits(self):
        def failing_handler(_payload):
            raise RuntimeError("boom")

        o = Orchestrator(self.db_path, "client-a", make_registry(failing_handler))
        try:
            t = o.submit("test", {"value": 1}, "fail-commits-1")
            sql = trace_sql(o.db)
            self.assertEqual(o.run_one(), t)
            begins = [s for s in sql if "BEGIN IMMEDIATE" in s.upper()]
            self.assertEqual(len(begins), 3)
            all_ops = [
                json.loads(r["details"])["phase"]
                for r in o.db.execute(
                    "SELECT details FROM events WHERE event='operation' ORDER BY id"
                ).fetchall()
            ]
            self.assertEqual(all_ops, ["started", "failed"])
        finally:
            o.db.close()

    def test_permitted_uses_single_query_and_in_memory_expiry(self):
        query_counts = []
        expiry_query_counts = []

        class InspectingAdapter(ProcessAdapter):
            def invoke(self, payload, permitted):
                sql.clear()
                self.assert_true_fn(permitted())
                query_counts.append(len(sql))

                # Simulate expired lease in memory: time.time() past task["expires"].
                sql.clear()
                future = time.time() + 10_000
                with mock.patch("core.time.time", return_value=future):
                    self.assert_false_fn(permitted())
                expiry_query_counts.append(len(sql))
                return dict(payload)

        adapter = InspectingAdapter("worker", 30)
        adapter.assert_true_fn = self.assertTrue
        adapter.assert_false_fn = self.assertFalse

        o = Orchestrator(self.db_path, "client-a", make_registry(adapter))
        try:
            sql = trace_sql(o.db)
            t = o.submit("test", {"value": 9}, "perm-1")
            self.assertEqual(o.run_one(), t)
            self.assertEqual(query_counts, [1])
            self.assertEqual(expiry_query_counts, [0])
        finally:
            o.db.close()

    def test_adaptive_polling_reduces_queries_by_at_least_85_percent(self):
        # Simulate a 240 s ProcessAdapter.invoke() run using a virtual monotonic clock.
        fake_now = [1000.0]
        duration = 240.0
        permitted_sql_queries = []

        class FakeProc:
            def __init__(self, stdout_file):
                self.pid = 999999
                self.returncode = 0
                self._stdout = stdout_file
                self._end = fake_now[0] + duration

            def communicate(self, input=None, timeout=None):
                step = timeout if timeout is not None else 0.0
                if fake_now[0] + step < self._end:
                    fake_now[0] += step
                    raise subprocess.TimeoutExpired(cmd="fake", timeout=step)
                fake_now[0] = self._end
                self._stdout.write(b'{"value": 5}')
                self._stdout.flush()
                return (None, None)

            def poll(self):
                return self.returncode

            def kill(self):
                pass

            def wait(self):
                return 0

        def fake_popen(cmd, **kwargs):
            return FakeProc(kwargs["stdout"])

        adapter = ProcessAdapter("worker", 290)
        o = Orchestrator(self.db_path, "client-a", make_registry(adapter))
        try:
            t = o.submit("test", {"value": 5}, "long-240s")
            sql = trace_sql(o.db)

            orig_invoke = adapter.invoke

            def counted_invoke(payload, permitted):
                def tracked_permitted():
                    before = len(sql)
                    ok = permitted()
                    permitted_sql_queries.append(len(sql) - before)
                    return ok

                with (
                    mock.patch.object(gateway.time, "monotonic", side_effect=lambda: fake_now[0]),
                    mock.patch.object(gateway.subprocess, "Popen", side_effect=fake_popen),
                    mock.patch.object(gateway.os, "killpg", side_effect=ProcessLookupError),
                ):
                    return orig_invoke(payload, tracked_permitted)

            adapter.invoke = counted_invoke
            self.assertEqual(o.run_one(), t)
            self.assertEqual(o.get(t)["status"], "review")

            total_queries = sum(permitted_sql_queries)
            baseline_queries = 2400  # 240s / 0.2s * 2 SQLite queries per tick
            reduction = 1.0 - (total_queries / baseline_queries)
            self.assertLessEqual(
                total_queries,
                300,
                f"Expected <= 300 SQLite polling queries for 240s run, got {total_queries}",
            )
            self.assertGreaterEqual(
                reduction,
                0.85,
                f"Expected >= 85% query reduction vs 2400 baseline, got {reduction:.1%}",
            )
        finally:
            o.db.close()

    def test_disable_adapter_kills_active_subprocess_within_1_2s(self):
        pid_file = Path(self.tmp.name) / "worker.pid"
        slow_script = Path(self.tmp.name) / "slow_worker.py"
        slow_script.write_text(
            "import os, sys, time\n"
            f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
            "sys.stdin.buffer.read()\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )

        adapter = ProcessAdapter("worker", 30)
        o = Orchestrator(self.db_path, "client-a", make_registry(adapter))
        kill_started = {}
        worker_done = threading.Event()
        errors = []

        def killer():
            deadline = time.monotonic() + 5.0
            while not pid_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            # Let the subprocess run long enough for polling interval to ramp.
            time.sleep(0.5)
            o2 = Orchestrator(self.db_path, "client-a", make_registry(adapter))
            try:
                kill_started["at"] = time.monotonic()
                o2.set_adapter("worker@1", False, "owner", "emergency stop")
            except BaseException as exc:
                errors.append(exc)
            finally:
                o2.db.close()

        orig_with_name = Path.with_name

        def patched_with_name(self_path, name):
            if name == "worker_entry.py":
                return slow_script
            return orig_with_name(self_path, name)

        try:
            t = o.submit("test", {"value": 3}, "kill-active-1")
            thread = threading.Thread(target=killer, daemon=True)
            thread.start()
            with mock.patch.object(Path, "with_name", patched_with_name):
                self.assertEqual(o.run_one(), t)
            finished_at = time.monotonic()
            worker_done.set()
            thread.join(timeout=5.0)

            self.assertEqual(errors, [])
            self.assertIn("at", kill_started)
            kill_elapsed = finished_at - kill_started["at"]
            self.assertLessEqual(
                kill_elapsed,
                1.2,
                f"Subprocess kill took {kill_elapsed:.3f}s (expected <= 1.2s)",
            )
            self.assertEqual(o.get(t)["status"], "blocked")

            # Confirm the killed process is no longer alive.
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            if os.name == "posix":
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
        finally:
            o.db.close()

    def test_worker_idle_backoff(self):
        results = iter([None, None, None, None, None, None, 101, None, None])

        class FakeOrchestrator:
            def run_one(self):
                return next(results)

        sleeps = []
        cli.run_worker(FakeOrchestrator(), sleep=sleeps.append, max_polls=9)
        self.assertEqual(sleeps, [0.5, 1.0, 2.0, 4.0, 5.0, 5.0, 0.5, 1.0])

    def test_concurrent_submit_under_two_idle_workers(self):
        stop = threading.Event()
        worker_errors = []

        def idle_worker():
            w = Orchestrator(self.db_path, "client-a", make_registry())
            try:
                while not stop.is_set():
                    w.claim()
                    time.sleep(0.005)
            except BaseException as exc:
                worker_errors.append(exc)
            finally:
                w.db.close()

        o = Orchestrator(self.db_path, "client-a", make_registry())
        threads = [threading.Thread(target=idle_worker, daemon=True) for _ in range(2)]
        try:
            for th in threads:
                th.start()
            for i in range(20):
                tid = o.submit("test", {"value": i}, f"concurrent-{i}")
                self.assertIsInstance(tid, int)
        finally:
            stop.set()
            for th in threads:
                th.join(timeout=5.0)
            o.db.close()
        self.assertEqual(worker_errors, [])


if __name__ == "__main__":
    unittest.main()
