import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import Orchestrator, fingerprint
from engineering_roles import LEGACY_VERSION, ROLE_SETS, ROLES, VERSION, normalize
from engineering_studio import run_studio, sample_brief
from studio_langgraph import build_role_graph, run_roles
from studio_packet_verify import verify_packet


class StudioLangGraphTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.brief = normalize("Synthetic report", "New feature", "Show a fixture report.",
                               "Include exactly the fixture totals.")

    def test_real_graph_matches_legacy_receipts_across_rosters_and_replays(self):
        for version in (VERSION, LEGACY_VERSION):
            graph = run_studio(self.root / "graph", self.brief, version=version, langgraph=True)
            expected = run_studio(self.root / "legacy", self.brief, version=version)
            self.assertEqual(graph, expected)
            self.assertEqual([r["evidence"]["role"] for r in graph["roles"]], list(ROLE_SETS[version]))
            with patch.object(Orchestrator, "run_one", side_effect=AssertionError("unexpected replay")):
                self.assertEqual(run_studio(self.root / "graph", self.brief, version=version, langgraph=True), graph)
            self.assertFalse(graph["release_authorized"])

    def test_compiled_graph_routes_only_to_next_role_or_stop(self):
        trace = []
        graph = build_role_graph(ROLES, lambda role: trace.append(role) is None and role != "architecture")
        seen = graph.invoke({"completed": 0, "blocked_at": None})
        self.assertEqual(seen, {"completed": 2, "blocked_at": "architecture"})
        self.assertEqual(tuple(trace), ROLES[:3])

    def test_missing_step_result_cannot_advance(self):
        touched = []
        with self.assertRaisesRegex(RuntimeError, "outcome missing"):
            run_roles(ROLES, lambda role: touched.append(role))
        self.assertEqual(touched, ["requirements"])

    def test_real_role_queue_failure_stops_after_verified_prefix(self):
        original = Orchestrator.run_one

        def pause_after_first(instance):
            row = instance.db.execute("SELECT kind FROM tasks WHERE status='queued'").fetchone()
            return original(instance) if row[0] == "studio.requirements" else None

        with patch.object(Orchestrator, "run_one", pause_after_first):
            blocked = run_studio(self.root, self.brief, langgraph=True)
        self.assertEqual((blocked["status"], blocked["phase"]), ("workflow_blocked", "delivery"))
        self.assertEqual(len(blocked["roles"]), 1)
        self.assertIsNone(blocked["fixture"])
        self.assertFalse(blocked["release_authorized"])
        with sqlite3.connect(self.root / blocked["job_id"] / "studio.sqlite") as db:
            self.assertEqual(db.execute("SELECT role FROM studio_receipts").fetchall(), [("requirements",)])
            self.assertEqual(db.execute("SELECT kind FROM tasks ORDER BY id").fetchall(),
                             [("studio.requirements",), ("studio.delivery",)])

    def test_modified_durable_evidence_cannot_pass_graph(self):
        accepted = run_studio(self.root, self.brief)
        with sqlite3.connect(self.root / accepted["job_id"] / "studio.sqlite") as db:
            row = db.execute("SELECT id,output FROM tasks WHERE kind='studio.requirements'").fetchone()
            modified = {**json.loads(row[1]), "summary": "Altered after verification"}
            db.execute("UPDATE tasks SET output=? WHERE id=?", (json.dumps(modified), row[0]))
        with self.assertRaisesRegex(RuntimeError, "Sealed role evidence changed"):
            run_studio(self.root, self.brief, langgraph=True)

    def test_graph_runs_real_builtin_fixture_and_does_not_trace_it(self):
        with patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true",
                                     "LANGSMITH_API_KEY": "fixture-not-a-secret"}):
            with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")) as network:
                with patch("socket.getaddrinfo", side_effect=AssertionError("network forbidden")) as dns:
                    packet = run_studio(self.root, sample_brief(), sample=True, langgraph=True)
        network.assert_not_called()
        dns.assert_not_called()
        self.assertEqual(packet["status"], "fixture_ready_for_owner_review")
        self.assertEqual([r["actual"] for r in packet["fixture"]["checks"]], [375, 0, 0])
        verification = verify_packet(packet)
        self.assertTrue(verification["fixture_verified"])
        self.assertEqual(verification["roles_verified"], len(ROLES))
        self.assertEqual(packet["job_id"], fingerprint([VERSION, sample_brief(), True]))

    def test_scoped_command_line_demo(self):
        script = Path(__file__).resolve().parents[1] / "studio_langgraph.py"
        cp = subprocess.run([sys.executable, str(script), "--sample"], check=True,
                            text=True, capture_output=True, timeout=45)
        result = json.loads(cp.stdout)
        self.assertEqual(result["engine"], "langgraph")
        self.assertEqual(result["status"], "fixture_ready_for_owner_review")
        self.assertEqual(result["verified_roles"], list(ROLES))
        self.assertFalse(result["release_authorized"])
