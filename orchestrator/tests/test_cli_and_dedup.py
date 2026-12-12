import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from evals.golden_domains import CASES
from signal_bus import Client

ORCH_DIR = Path(__file__).resolve().parents[1]


class CrossSourceDedupAndCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _cli(self, *args, edition="enterprise", client="cli-test", check=True):
        cmd = [
            sys.executable,
            "client_cli.py",
            "--root",
            str(self.root),
            "--client",
            client,
            "--edition",
            edition,
            *args,
        ]
        res = subprocess.run(cmd, cwd=ORCH_DIR, text=True, capture_output=True)
        if check:
            self.assertEqual(res.returncode, 0, res.stderr)
            return json.loads(res.stdout)
        return res

    def test_cross_source_dedup_and_same_source_conflict(self):
        domain, kind, payload, _ = CASES["executive-operations"]
        c = Client(self.root, "dedup-client", "enterprise")
        try:
            t1 = c.publish(domain, "git-hook", "pr-42-commit-abc123", kind, payload)
            t2 = c.publish(domain, "ci-cron", "pr-42-commit-abc123", kind, payload)
            self.assertEqual(t1, 1)
            self.assertEqual(t2, 1)

            o = c.domains[domain]
            signals = o.db.execute("SELECT source, occurrence, task_id FROM signals ORDER BY source").fetchall()
            self.assertEqual(len(signals), 2)
            self.assertEqual([s["source"] for s in signals], ["ci-cron", "git-hook"])
            self.assertTrue(all(s["task_id"] == 1 for s in signals))

            task_count = o.db.execute("SELECT count(*) FROM tasks").fetchone()[0]
            self.assertEqual(task_count, 1)

            dedup_events = o.list_events(event="deduplicated")
            self.assertEqual(len(dedup_events), 1)
            self.assertEqual(dedup_events[0]["event"], "deduplicated")
            self.assertEqual(dedup_events[0]["details"], {"task": 1})

            # Distinct occurrence still creates a distinct task.
            t3 = c.publish(domain, "ci-cron", "pr-43-commit-def456", kind, payload)
            self.assertEqual(t3, 2)

            # Same-source replay with modified payload still raises ValueError.
            modified = {**payload, "as_of": "2026-01-03"}
            with self.assertRaises(ValueError):
                c.publish(domain, "git-hook", "pr-42-commit-abc123", kind, modified)
        finally:
            c.close()

    def test_orchestrator_readonly_helpers_and_validation(self):
        domain, kind, payload, _ = CASES["business-growth"]
        c = Client(self.root, "helper-client", "enterprise")
        try:
            o = c.domains[domain]
            self.assertEqual(o.list_tasks(), [])
            self.assertEqual(o.list_events(), [])
            self.assertEqual(o.queue_counts(), {})

            t1 = c.publish(domain, "src-a", "occ-1", kind, payload)
            t2 = c.publish(domain, "src-a", "occ-2", kind, payload)
            self.assertEqual(o.queue_counts(), {"queued": 2})

            tasks = o.list_tasks(status="queued", kind=kind, limit=1)
            self.assertEqual(len(tasks), 1)
            self.assertEqual(tasks[0]["id"], t1)
            self.assertEqual(
                set(tasks[0].keys()),
                {"id", "status", "kind", "agent", "attempts", "created", "error"},
            )
            self.assertNotIn("payload", tasks[0])

            events_t2 = o.list_events(task_id=t2)
            self.assertEqual(len(events_t2), 1)
            self.assertEqual(events_t2[0]["event"], "submitted")
            self.assertEqual(events_t2[0]["details"]["task"], t2)

            for bad in (0, -5, True):
                with self.assertRaises(ValueError):
                    o.list_tasks(limit=bad)
                with self.assertRaises(ValueError):
                    o.list_events(limit=bad)
        finally:
            c.close()

    def test_cli_drain_list_events_metrics_and_status(self):
        exec_domain, exec_kind, exec_payload, _ = CASES["executive-operations"]
        growth_domain, growth_kind, growth_payload, _ = CASES["business-growth"]
        exec_file = self.root / "exec.json"
        growth_file = self.root / "growth.json"
        exec_file.write_text(json.dumps(exec_payload), encoding="utf-8")
        growth_file.write_text(json.dumps(growth_payload), encoding="utf-8")

        # Cross-source publish via CLI deduplicates to task 1.
        t1 = self._cli(
            "publish", exec_domain, exec_kind,
            "--source", "git-hook", "--occurrence", "pr-42-commit-abc123", "--file", str(exec_file),
        )
        t1_dup = self._cli(
            "publish", exec_domain, exec_kind,
            "--source", "ci-cron", "--occurrence", "pr-42-commit-abc123", "--file", str(exec_file),
        )
        self.assertEqual(t1, 1)
        self.assertEqual(t1_dup, 1)

        # Publish a second distinct business task.
        t2 = self._cli(
            "publish", growth_domain, growth_kind,
            "--source", "ci-cron", "--occurrence", "growth-1", "--file", str(growth_file),
        )
        self.assertEqual(t2, 2)

        # Status includes adapters, metrics, and queue_counts for every enabled domain.
        status_before = self._cli("status")
        self.assertEqual(set(status_before.keys()), {"personal", "business"})
        for dom_status in status_before.values():
            self.assertIn("adapters", dom_status)
            self.assertIn("metrics", dom_status)
            self.assertIn("queue_counts", dom_status)
        self.assertEqual(status_before["business"]["queue_counts"], {"queued": 2})

        # Bounded drain with --max-tasks 1 leaves 1 task queued.
        first_drain = self._cli("drain", "business", "--max-tasks", "1")
        self.assertEqual(first_drain, {"domain": "business", "processed": [1], "remaining_queued": 1})

        # Drain remaining up to cap 10.
        second_drain = self._cli("drain", "business", "--max-tasks", "10")
        self.assertEqual(second_drain, {"domain": "business", "processed": [2], "remaining_queued": 0})

        # List review tasks without exposing raw payload bodies.
        review_tasks = self._cli("list", "business", "--status", "review")
        self.assertEqual([t["id"] for t in review_tasks], [1, 2])
        for t in review_tasks:
            self.assertEqual(
                set(t.keys()),
                {"id", "status", "kind", "agent", "attempts", "created", "error"},
            )
            self.assertNotIn("payload", t)
            self.assertNotIn("output", t)

        # List with kind and limit filters.
        filtered = self._cli("list", "business", "--kind", growth_kind, "--limit", "1")
        self.assertEqual([t["id"] for t in filtered], [2])

        # Events filtered by event name and task ID.
        dedup_events = self._cli("events", "business", "--event", "deduplicated")
        self.assertEqual(len(dedup_events), 1)
        self.assertEqual(dedup_events[0]["details"], {"task": 1})

        t2_events = self._cli("events", "business", "--task-id", "2", "--limit", "20")
        self.assertTrue(len(t2_events) >= 2)
        self.assertTrue(all(ev["details"].get("task") == 2 for ev in t2_events))

        # Metrics exposes both task latency metrics and attempt metrics.
        metrics = self._cli("metrics", "business")
        self.assertIn("tasks", metrics)
        self.assertIn("attempts", metrics)
        self.assertTrue(len(metrics["tasks"]) >= 2)
        self.assertTrue(len(metrics["attempts"]) >= 2)
        for row in metrics["tasks"]:
            self.assertIn("avg_ms", row)
            self.assertIn("tasks", row)

        # Status after drain reflects review backlog.
        status_after = self._cli("status")
        self.assertEqual(status_after["business"]["queue_counts"], {"review": 2})

        # Invalid CLI bounds fail cleanly.
        self.assertEqual(self._cli("drain", "business", "--max-tasks", "0", check=False).returncode, 2)
        self.assertEqual(self._cli("list", "business", "--limit", "0", check=False).returncode, 2)
        self.assertEqual(self._cli("events", "business", "--limit", "0", check=False).returncode, 2)
