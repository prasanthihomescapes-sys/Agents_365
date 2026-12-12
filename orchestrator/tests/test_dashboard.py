import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from streamlit.testing.v1 import AppTest

from domain_contracts import SPECS, registry
import domain_workers
from evals.golden_domains import CASES
from signal_bus import Client

ROOT = Path(__file__).resolve().parents[2]
APP_PATH = str(ROOT / "streamlit_app.py")


class ExecutiveContractAndInspectionTests(unittest.TestCase):
    def test_executive_schema_accepts_optional_model_and_rejects_extra(self):
        reg = registry("enterprise", "business")
        base_payload = {
            "transcript": "Maya: We approved the pilot.",
            "demo": False,
            "as_of": "2026-11-28",
        }
        self.assertEqual(reg.eligible("executive.meeting", base_payload), ["executive-operations@1"])
        with_model = {**base_payload, "model": "llama3.2:3b"}
        self.assertEqual(reg.eligible("executive.meeting", with_model), ["executive-operations@1"])
        with_extra = {**with_model, "unexpected": True}
        self.assertEqual(reg.eligible("executive.meeting", with_extra), [])

    def test_executive_worker_receives_demo_false_and_explicit_model(self):
        captured = {}

        class _FakeGraph:
            def invoke(self, state):
                captured.update(state)
                return {
                    "accepted": [
                        {
                            "kind": "action",
                            "text": "Deliver dashboard",
                            "owner": "Arun",
                            "deadline": "Friday",
                            "evidence": "Arun: I will deliver the dashboard by Friday.",
                        }
                    ],
                    "issues": [],
                    "minutes": "# Draft meeting minutes",
                    "email": "Subject: Draft meeting follow-up",
                }

        payload = {
            "transcript": "Arun: I will deliver the dashboard by Friday.",
            "demo": False,
            "as_of": "2026-11-28",
            "model": "llama3.2:3b",
        }
        with mock.patch.dict("sys.modules", {"agent": SimpleNamespace(build_graph=lambda: _FakeGraph())}):
            result = domain_workers.executive(payload)
        self.assertIs(captured["demo"], False)
        self.assertEqual(captured["model"], "llama3.2:3b")
        self.assertEqual(result["brief"]["commitments"], 1)

    def test_orchestrator_readonly_inspection_methods(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = Client(tmp, "inspect-client", "enterprise")
            try:
                domain, kind, payload, _ = CASES["personal-finance"]
                o = c.domains[domain]
                tid = c.publish(domain, "unit-test", "occ-1", kind, payload)
                o.run_one()
                tasks = o.list_tasks(status="review")
                self.assertEqual([t["id"] for t in tasks], [tid])
                plans = o.attempt_plans(tid)
                grades = o.attempt_grades(tid)
                self.assertEqual(len(plans), 1)
                self.assertEqual(len(grades), 1)
                self.assertEqual(grades[0]["score"], 100)
                self.assertEqual(o.list_reviews(tid), [])
                o.review(tid, True, "local-owner")
                reviews = o.list_reviews(tid)
                self.assertEqual(len(reviews), 1)
                self.assertEqual(reviews[0]["accepted"], 1)
                self.assertEqual(reviews[0]["reviewer"], "local-owner")
            finally:
                c.close()


class DashboardAppTests(unittest.TestCase):
    def test_public_sandbox_default_env_hides_owner_controls(self):
        env_patch = {k: v for k, v in os.environ.items() if k != "AGENTS365_LOCAL_OWNER_MODE"}
        with mock.patch.dict(os.environ, env_patch, clear=True):
            at = AppTest.from_file(APP_PATH, default_timeout=90).run()
            self.assertFalse(at.exception)
            self.assertEqual(len(at.button), 1)
            self.assertEqual(at.button[0].label, "Run fictional golden transactions")
            self.assertEqual(len(at.text_input), 0)
            self.assertEqual(len(at.text_area), 0)
            self.assertEqual(len(at.toggle), 0)
            self.assertEqual(len(at.sidebar.text_input), 0)
            self.assertEqual(len(at.sidebar.checkbox), 0)

    def test_local_owner_mode_submit_all_six_persist_review_and_stale_fencing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"AGENTS365_LOCAL_OWNER_MODE": "1"}):
                at = AppTest.from_file(APP_PATH, default_timeout=90).run()
                self.assertFalse(at.exception)
                # Configure sidebar workspace root, client id, reviewer label
                at.sidebar.text_input(key="local_workspace_root").set_value(tmp)
                at.sidebar.text_input(key="local_client_id").set_value("dogfood-1")
                at.sidebar.text_input(key="local_reviewer_label").set_value("alice")
                at.run()
                self.assertFalse(at.exception)

                # Verify governance warning about unauthenticated local audit labels
                info_texts = [el.value for el in at.info]
                self.assertTrue(any("not authenticated identities" in txt for txt in info_texts))

                # Submit custom payloads across all six agents
                for agent_name in SPECS:
                    at.selectbox(key="local_submit_agent").select(agent_name).run()
                    self.assertFalse(at.exception)
                    at.text_input(key="local_submit_occurrence").set_value(f"custom-{agent_name}")
                    if agent_name == "executive-operations":
                        # Uses built-in sample in demo mode; also passes sidebar model
                        at.text_input(key="local_exec_as_of").set_value("2026-11-28")
                    else:
                        custom_payload = json.dumps(CASES[agent_name][2])
                        at.text_area(key=f"local_payload:{agent_name}").set_value(custom_payload)
                    at.button(key="local_submit_run").click().run()
                    self.assertFalse(at.exception, f"Failed submitting {agent_name}: {at.exception}")

                # Confirm durable SQLite rows exist in personal/state.db and business/state.db
                self.assertTrue((Path(tmp) / "personal" / "state.db").exists())
                self.assertTrue((Path(tmp) / "business" / "state.db").exists())

                # Fresh AppTest rerun confirms durability across reruns
                at2 = AppTest.from_file(APP_PATH, default_timeout=90).run()
                at2.sidebar.text_input(key="local_workspace_root").set_value(tmp)
                at2.sidebar.text_input(key="local_client_id").set_value("dogfood-1")
                at2.sidebar.text_input(key="local_reviewer_label").set_value("alice")
                at2.run()
                self.assertFalse(at2.exception)

                metrics = {m.label: m.value for m in at2.metric}
                self.assertEqual(metrics["Awaiting review"], "6")
                self.assertEqual(metrics["Accepted"], "0")
                self.assertEqual(metrics["Blocked adapters"], "0")

                # Accept personal task #1 and reject business task #1
                at2.button(key="accept:personal:1").click().run()
                self.assertFalse(at2.exception)
                at2.button(key="reject:business:1").click().run()
                self.assertFalse(at2.exception)

                # Verify DB state after accept/reject
                c = Client(tmp, "dogfood-1", "enterprise")
                try:
                    p1 = c.domains["personal"].get(1)
                    b1 = c.domains["business"].get(1)
                    self.assertEqual(p1["status"], "succeeded")
                    self.assertEqual(b1["status"], "rejected")
                    p_rev = c.domains["personal"].list_reviews(1)
                    b_rev = c.domains["business"].list_reviews(1)
                    self.assertEqual(len(p_rev), 1)
                    self.assertEqual(p_rev[0]["accepted"], 1)
                    self.assertEqual(p_rev[0]["reviewer"], "alice")
                    self.assertEqual(len(b_rev), 1)
                    self.assertEqual(b_rev[0]["accepted"], 0)
                    self.assertEqual(b_rev[0]["reviewer"], "alice")
                    # Capture a plan hash to verify Audit History renders it
                    plan_hash = c.domains["personal"].attempt_plans(1)[0]["plan_hash"]
                finally:
                    c.close()

                # Disable personal-finance adapter in sidebar -> task #2 (personal-finance) becomes stale
                pf_key = f"local_adapter:{tmp}:dogfood-1:enterprise:personal-finance"
                at2.sidebar.checkbox(key=pf_key).uncheck().run()
                self.assertFalse(at2.exception)

                metrics_after = {m.label: m.value for m in at2.metric}
                self.assertEqual(metrics_after["Accepted"], "1")
                self.assertEqual(metrics_after["Blocked adapters"], "1")
                self.assertTrue(at2.button(key="accept:personal:2").disabled)
                self.assertTrue(any("stale or disabled" in w.value for w in at2.warning))

                # Audit History displays frozen plan_hash, plan JSON, attempt_grades, and reviews metadata
                md_text = "\n".join(el.value for el in at2.markdown)
                self.assertIn(plan_hash, md_text)
                self.assertIn("alice", md_text)
                self.assertIn("100/100", md_text)
