import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from adapters import registry
from core import Contract, Orchestrator, Registry
from domain_contracts import EDITIONS
from evals.golden_domains import CASES
from signal_bus import Client

SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}


class ConcurrencyTests(unittest.TestCase):
    def test_concurrent_workflow_branches_match_sequential(self):
        row = {"id": "r1", "task": "Report", "owner": "", "deadline": "2026-01-01", "evidence": "Report"}
        with tempfile.TemporaryDirectory() as seq_dir, tempfile.TemporaryDirectory() as conc_dir:
            o_seq = Orchestrator(Path(seq_dir) / "state.db", "seq-client", registry())
            o_conc = Orchestrator(Path(conc_dir) / "state.db", "conc-client", registry())
            try:
                seq_risk = o_seq.submit("commitments.risk", {"records": [row], "as_of": "2026-01-02"}, "risk")
                seq_draft = o_seq.submit("followup.draft", {"records": [row]}, "draft")
                seq_ids = o_seq.run_concurrent(max_workers=1)

                conc_risk = o_conc.submit("commitments.risk", {"records": [row], "as_of": "2026-01-02"}, "risk")
                conc_draft = o_conc.submit("followup.draft", {"records": [row]}, "draft")
                conc_ids = o_conc.run_concurrent(max_workers=2)

                self.assertEqual(seq_ids, [seq_risk, seq_draft])
                self.assertCountEqual(conc_ids, [conc_risk, conc_draft])

                for seq_id, conc_id in ((seq_risk, conc_risk), (seq_draft, conc_draft)):
                    seq_task = o_seq.get(seq_id)
                    conc_task = o_conc.get(conc_id)
                    self.assertEqual(conc_task["status"], "review", conc_task["error"])
                    self.assertEqual(conc_task["status"], seq_task["status"])
                    self.assertEqual(json.loads(conc_task["output"]), json.loads(seq_task["output"]))
                    self.assertEqual(json.loads(conc_task["evaluation"]), json.loads(seq_task["evaluation"]))
            finally:
                o_seq.db.close()
                o_conc.db.close()

    def test_per_thread_wal_connections_and_sequential_fallback(self):
        barrier = threading.Barrier(2, timeout=5)
        observed = []
        lock = threading.Lock()

        with tempfile.TemporaryDirectory() as tmp:
            reg = Registry()

            def make_handler(use_barrier):
                def handler(payload):
                    conn = o.db
                    journal = conn.execute("PRAGMA journal_mode").fetchone()[0].lower()
                    busy_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
                    with lock:
                        observed.append((threading.get_ident(), id(conn), journal, busy_timeout))
                    if use_barrier:
                        barrier.wait()
                    return dict(payload)

                return handler

            reg.register(Contract("a", "1", ("k1",), SCHEMA, SCHEMA, "1", "exact"), make_handler(True), lambda p, out: {"passed": p == out})
            reg.register(Contract("b", "1", ("k2",), SCHEMA, SCHEMA, "1", "exact"), make_handler(True), lambda p, out: {"passed": p == out})
            reg.register(Contract("c", "1", ("k3",), SCHEMA, SCHEMA, "1", "exact"), make_handler(False), lambda p, out: {"passed": p == out})

            o = Orchestrator(Path(tmp) / "state.db", "wal-client", reg)
            try:
                main_tid = threading.get_ident()
                main_conn_id = id(o.db)

                t1 = o.submit("k1", {"value": 1}, "t1")
                t2 = o.submit("k2", {"value": 2}, "t2")
                done = o.run_concurrent(max_workers=2)
                self.assertCountEqual(done, [t1, t2])
                self.assertEqual(len(observed), 2)
                tids = {entry[0] for entry in observed}
                conn_ids = {entry[1] for entry in observed}
                self.assertEqual(len(tids), 2)
                self.assertEqual(len(conn_ids), 2)
                self.assertNotIn(main_conn_id, conn_ids)
                for _, _, journal, busy_timeout in observed:
                    self.assertEqual(journal, "wal")
                    self.assertGreaterEqual(busy_timeout, 5000)

                observed.clear()
                t3 = o.submit("k3", {"value": 3}, "t3")
                seq_done = o.run_concurrent(max_workers=1)
                self.assertEqual(seq_done, [t3])
                self.assertEqual(observed[0][0], main_tid)
                self.assertEqual(observed[0][1], main_conn_id)

                with self.assertRaises(ValueError):
                    o.run_concurrent(max_workers=0)
            finally:
                o.db.close()

    def test_mid_run_kill_switch_blocks_target_while_sibling_finishes(self):
        both_started = threading.Barrier(3, timeout=5)
        release_workers = threading.Event()

        with tempfile.TemporaryDirectory() as tmp:
            reg = Registry()

            def worker_handler(payload):
                both_started.wait()
                self.assertTrue(release_workers.wait(timeout=5))
                return dict(payload)

            reg.register(Contract("target", "1", ("target.kind",), SCHEMA, SCHEMA, "1", "exact"), worker_handler, lambda p, out: {"passed": p == out})
            reg.register(Contract("sibling", "1", ("sibling.kind",), SCHEMA, SCHEMA, "1", "exact"), worker_handler, lambda p, out: {"passed": p == out})

            o = Orchestrator(Path(tmp) / "state.db", "kill-client", reg)
            try:
                t_target = o.submit("target.kind", {"value": 1}, "target-1")
                t_sibling = o.submit("sibling.kind", {"value": 2}, "sibling-1")

                drain_result = {}

                def run_pool():
                    drain_result["ids"] = o.run_concurrent(max_workers=2)

                runner = threading.Thread(target=run_pool)
                runner.start()
                both_started.wait()
                o.set_adapter("target@1", False, "owner", "mid-run kill test")
                release_workers.set()
                runner.join(timeout=10)
                self.assertFalse(runner.is_alive())

                self.assertCountEqual(drain_result["ids"], [t_target, t_sibling])
                target_row = o.get(t_target)
                sibling_row = o.get(t_sibling)
                self.assertEqual(target_row["status"], "blocked")
                self.assertEqual(target_row["error"], "AdapterStopped")
                self.assertIsNone(target_row["output"])
                self.assertEqual(sibling_row["status"], "review")
                self.assertEqual(json.loads(sibling_row["output"]), {"value": 2})
            finally:
                o.db.close()

    def test_enterprise_dashboard_concurrent_matches_sequential(self):
        edition = "enterprise"

        def run_mode(concurrent):
            results = {}
            grades = {}
            with tempfile.TemporaryDirectory() as root:
                c = Client(root, "public-demo", edition)
                try:
                    tasks = {}
                    for name in EDITIONS[edition]:
                        d, k, p, _ = CASES[name]
                        t = c.publish(d, "fixture", name, k, p)
                        tasks[name] = (d, t)
                        if not concurrent:
                            c.domains[d].run_one()
                    if concurrent:
                        with ThreadPoolExecutor(max_workers=min(2, len(c.domains))) as pool:
                            futures = [pool.submit(o.run_concurrent, 2) for o in c.domains.values()]
                            for f in futures:
                                f.result()
                    for name in EDITIONS[edition]:
                        d, t = tasks[name]
                        row = c.domains[d].get(t)
                        results[name] = {
                            "state": row["status"],
                            "result": json.loads(row["output"]) if row["output"] else None,
                            "error": row["error"],
                        }
                        grades[name] = json.loads(row["evaluation"]) if row["evaluation"] else None
                finally:
                    c.close()
            return results, grades

        seq_results, seq_grades = run_mode(False)
        conc_results, conc_grades = run_mode(True)
        self.assertEqual(list(conc_results.keys()), list(EDITIONS[edition]))
        self.assertEqual(list(conc_grades.keys()), list(EDITIONS[edition]))
        self.assertEqual(conc_results, seq_results)
        self.assertEqual(conc_grades, seq_grades)

    def test_cli_run_workers_drains_branches(self):
        row = {"id": "r1", "task": "Report", "owner": "", "deadline": "2026-01-01", "evidence": "Report"}
        orch_dir = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "cli.db"
            o = Orchestrator(db_path, "cli-test", registry())
            try:
                risk_id = o.submit("commitments.risk", {"records": [row], "as_of": "2026-01-02"}, "risk")
                draft_id = o.submit("followup.draft", {"records": [row]}, "draft")
            finally:
                o.db.close()

            res = subprocess.run(
                [sys.executable, "cli.py", "--client", "cli-test", "--db", str(db_path), "run", "--workers", "2"],
                cwd=orch_dir,
                check=True,
                text=True,
                capture_output=True,
            )
            processed = json.loads(res.stdout)
            self.assertCountEqual(processed, [risk_id, draft_id])

            bad = subprocess.run(
                [sys.executable, "cli.py", "--client", "cli-test", "--db", str(db_path), "run", "--workers", "0"],
                cwd=orch_dir,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(bad.returncode, 0)

    def test_release_check_records_evidence_and_exits_nonzero_on_failure(self):
        script_path = Path(__file__).resolve().parents[2] / "scripts" / "release_check.py"
        spec = importlib.util.spec_from_file_location("release_check_mod", script_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        def fail_stage():
            mod._log("failing stage log")
            raise RuntimeError("boom")

        def ok_stage(label):
            def _fn():
                mod._log(f"ok {label}")

            return _fn

        with tempfile.TemporaryDirectory() as tmp:
            evidence_path = Path(tmp) / "evidence.json"
            buf = io.StringIO()
            with (
                mock.patch.dict(os.environ, {"RELEASE_EVIDENCE": str(evidence_path)}),
                mock.patch.object(mod, "run", return_value="deadbeef\n"),
                mock.patch.object(mod, "preflight", ok_stage("preflight")),
                mock.patch.object(mod, "tests", side_effect=lambda d: ok_stage(d)()),
                mock.patch.object(mod, "smoke", fail_stage),
                mock.patch.object(mod, "dashboard", ok_stage("dashboard")),
                redirect_stdout(buf),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    mod.main(["--max-workers", "3"])
                self.assertEqual(ctx.exception.code, 1)

            evidence = json.loads(evidence_path.read_text())
            self.assertEqual(
                list(evidence["stages"].keys()),
                ["preflight", "meeting_tests", "orchestrator_tests", "cli_smoke", "dashboard_smoke"],
            )
            self.assertEqual(evidence["stages"]["cli_smoke"], "failed")
            self.assertEqual(evidence["stages"]["preflight"], "passed")
            self.assertEqual(evidence["stages"]["dashboard_smoke"], "passed")
            output = buf.getvalue()
            self.assertLess(output.index("=== stage: preflight"), output.index("=== stage: cli_smoke"))
            self.assertLess(output.index("=== stage: cli_smoke"), output.index("=== stage: dashboard_smoke"))


if __name__ == "__main__":
    unittest.main()
