import os
import sys
import tempfile
import unittest
from pathlib import Path

import domain_workers
from evals.golden_domains import CASES
from gateway import AdapterFailure, AdapterStopped, AdapterTimeout, ProcessAdapter
from signal_bus import Client


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class WorkerPoolTests(unittest.TestCase):
    def test_consecutive_tasks_reuse_same_worker_pid(self):
        _, _, payload, expected = CASES["personal-finance"]
        adapter = ProcessAdapter("personal-finance", 10)
        try:
            out1 = adapter.invoke(payload, lambda: True)
            pid1 = adapter.pid
            self.assertIsNotNone(pid1)
            self.assertEqual(out1, expected)

            out2 = adapter.invoke(payload, lambda: True)
            pid2 = adapter.pid
            self.assertEqual(pid2, pid1)
            self.assertEqual(out2, expected)
        finally:
            adapter.close()

    def test_permitted_false_mid_task_kills_worker_and_forces_new_pid(self):
        _, _, payload, expected = CASES["personal-finance"]
        adapter = ProcessAdapter("personal-finance", 10)
        try:
            out1 = adapter.invoke(payload, lambda: True)
            pid1 = adapter.pid
            self.assertIsNotNone(pid1)
            self.assertEqual(out1, expected)

            calls = 0

            def flip_mid_task():
                nonlocal calls
                calls += 1
                # True before dispatch, False during non-blocking polling.
                return calls == 1

            with self.assertRaises(AdapterStopped):
                adapter.invoke(payload, flip_mid_task)
            self.assertGreaterEqual(calls, 2)
            self.assertIsNone(adapter.pid)
            self.assertFalse(_pid_alive(pid1))

            out2 = adapter.invoke(payload, lambda: True)
            pid2 = adapter.pid
            self.assertIsNotNone(pid2)
            self.assertNotEqual(pid2, pid1)
            self.assertEqual(out2, expected)
        finally:
            adapter.close()

    def test_client_close_leaves_zero_running_workers(self):
        with tempfile.TemporaryDirectory() as root:
            client = Client(root, "pool-close", "enterprise")
            pids = []
            try:
                for name, (domain, kind, payload, _) in CASES.items():
                    tid = client.publish(domain, "fixture", f"close-{name}", kind, payload)
                    orch = client.domains[domain]
                    self.assertEqual(orch.run_one(), tid)
                    self.assertEqual(orch.get(tid)["status"], "review")
                for orch in client.domains.values():
                    for _, handler, _ in orch.registry.entries.values():
                        if isinstance(handler, ProcessAdapter):
                            self.assertIsNotNone(handler.pid)
                            self.assertTrue(_pid_alive(handler.pid))
                            pids.append(handler.pid)
                self.assertEqual(len(pids), 6)
            finally:
                client.close()

            for orch in client.domains.values():
                for _, handler, _ in orch.registry.entries.values():
                    if isinstance(handler, ProcessAdapter):
                        self.assertIsNone(handler.pid)
            for pid in pids:
                self.assertFalse(_pid_alive(pid), f"worker pid {pid} still running after Client.close()")

    def test_executive_graph_not_recompiled_on_second_invocation(self):
        meeting_dir = str(Path(__file__).resolve().parents[2] / "meeting-to-action")
        if meeting_dir not in sys.path:
            sys.path.insert(0, meeting_dir)
        import agent

        _, _, payload, _ = CASES["executive-operations"]
        orig_build_graph = agent.build_graph
        orig_cached = domain_workers._MEETING_GRAPH
        compile_count = 0

        def counting_build_graph():
            nonlocal compile_count
            compile_count += 1
            return orig_build_graph()

        agent.build_graph = counting_build_graph
        domain_workers._MEETING_GRAPH = None
        try:
            out1 = domain_workers.executive(payload)
            out2 = domain_workers.executive(payload)
            self.assertEqual(compile_count, 1, "build_graph() was recompiled on second executive-operations invocation")
            self.assertEqual(out1, out2)
        finally:
            agent.build_graph = orig_build_graph
            domain_workers._MEETING_GRAPH = orig_cached

        # Also verify warm subprocess reuse on executive-operations.
        adapter = ProcessAdapter("executive-operations", 30)
        try:
            r1 = adapter.invoke(payload, lambda: True)
            pid1 = adapter.pid
            self.assertIsNotNone(pid1)
            r2 = adapter.invoke(payload, lambda: True)
            self.assertEqual(adapter.pid, pid1)
            self.assertEqual(r1, r2)
        finally:
            adapter.close()

    def test_generation_fenced_recycling(self):
        _, _, payload, expected = CASES["personal-finance"]
        adapter = ProcessAdapter("personal-finance", 10)
        try:
            self.assertEqual(adapter.invoke(payload, lambda: True, generation=0), expected)
            pid0 = adapter.pid
            self.assertEqual(adapter.invoke(payload, lambda: True, generation=0), expected)
            self.assertEqual(adapter.pid, pid0)

            self.assertEqual(adapter.invoke(payload, lambda: True, generation=1), expected)
            pid1 = adapter.pid
            self.assertIsNotNone(pid1)
            self.assertNotEqual(pid1, pid0)
            self.assertFalse(_pid_alive(pid0))
        finally:
            adapter.close()

    def test_worker_crash_and_timeout_recycle_cleanly(self):
        _, _, payload, expected = CASES["personal-finance"]
        adapter = ProcessAdapter("personal-finance", 10)
        try:
            self.assertEqual(adapter.invoke(payload, lambda: True), expected)
            pid1 = adapter.pid
            with self.assertRaises(AdapterFailure):
                adapter.invoke({"bad": "payload"}, lambda: True)
            self.assertIsNone(adapter.pid)
            self.assertFalse(_pid_alive(pid1))

            self.assertEqual(adapter.invoke(payload, lambda: True), expected)
            pid2 = adapter.pid
            self.assertIsNotNone(pid2)
            self.assertNotEqual(pid2, pid1)
        finally:
            adapter.close()

        short_adapter = ProcessAdapter("executive-operations", 0.0001)
        try:
            _, _, exec_payload, _ = CASES["executive-operations"]
            with self.assertRaises(AdapterTimeout):
                short_adapter.invoke(exec_payload, lambda: True)
            self.assertIsNone(short_adapter.pid)
        finally:
            short_adapter.close()


if __name__ == "__main__":
    unittest.main()
