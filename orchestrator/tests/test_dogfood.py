"""Regression and end-to-end tests for the self-hosted Ollama dogfooding runner."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from jsonschema import validate

from domain_contracts import SPECS
from dogfood_runner import (
    CLOUD_MODEL_ERROR,
    OLLAMA_UNAVAILABLE_ERROR,
    SIX_AGENTS,
    STUDIO_CATALOG,
    STUDIO_ROLES,
    STUDIO_VERSION,
    ensure_outside_repo,
    poll_once,
    require_local_model,
    run_dogfood_once,
)
from repo_signals import _read_repo_file
from engineering_roles import INTAKE as STUDIO_INTAKE
from repo_signals import build_domain_signals, build_studio_request
from signal_bus import Client

EXPECTED_STUDIO_ROLES = (
    "requirements",
    "delivery",
    "architecture",
    "ux",
    "data",
    "infrastructure",
    "network",
    "security",
    "build_systems",
    "build",
    "code_review",
    "qa",
    "docs",
    "operations",
    "release",
)

REPO_ROOT = Path(__file__).resolve().parents[2]
ORCH_DIR = Path(__file__).resolve().parents[1]


def _extract_grounded_items(transcript):
    """Build strictly grounded items directly from verbatim lines of the transcript."""
    items = []
    for raw_line in transcript.splitlines():
        line = raw_line.strip()
        if not line or ":" not in line:
            continue
        speaker, rest = line.split(":", 1)
        speaker = speaker.strip()
        rest = rest.strip()
        due_match = re.search(r"\bby\s+(\d{4}-\d{2}-\d{2})\b", rest)
        deadline = due_match.group(1) if due_match else ""
        low = rest.lower()
        if "approved" in low:
            items.append(
                {
                    "kind": "decision",
                    "text": rest.rstrip("."),
                    "owner": "",
                    "deadline": "",
                    "evidence": line,
                }
            )
        elif "i will " in low:
            items.append(
                {
                    "kind": "action",
                    "text": rest.rstrip("."),
                    "owner": speaker,
                    "deadline": deadline,
                    "evidence": line,
                }
            )
        elif "need to" in low or "still need" in low:
            items.append(
                {
                    "kind": "question",
                    "text": rest.rstrip("."),
                    "owner": "",
                    "deadline": "",
                    "evidence": line,
                }
            )
    return items


class _LoopbackOllamaServer:
    """Minimal loopback HTTP server speaking Ollama's /api/chat contract."""

    def __init__(self):
        self.requests = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/api/tags":
                    body = json.dumps({"models": [{"name": "qwen2.5:3b"}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                parent.requests.append(payload)
                user_msg = next(
                    (m["content"] for m in payload.get("messages", []) if m.get("role") == "user"),
                    "{}",
                )
                data = json.loads(user_msg)
                items = _extract_grounded_items(data.get("transcript", ""))
                body = json.dumps(
                    {"message": {"role": "assistant", "content": json.dumps({"items": items})}}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 11434), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class DogfoodRunnerTests(unittest.TestCase):
    def test_studio_roster_and_intake_request_cover_all_15_roles(self):
        self.assertEqual(STUDIO_VERSION, "studio-v2")
        self.assertEqual(STUDIO_ROLES, EXPECTED_STUDIO_ROLES)
        self.assertEqual(len(STUDIO_ROLES), 15)
        self.assertEqual(tuple(STUDIO_CATALOG.keys()), EXPECTED_STUDIO_ROLES)

        request = build_studio_request(
            REPO_ROOT,
            ref="HEAD",
            pr_summaries=[{"number": 43, "title": "Add polling runner"}],
        )
        validate(request, STUDIO_INTAKE)
        self.assertEqual(request["data_class"], "Synthetic or non-sensitive only")
        self.assertGreaterEqual(len(request["criteria"]), 2)

    def test_real_repo_signals_conform_to_all_six_contracts(self):
        signals, meta = build_domain_signals(
            REPO_ROOT,
            ref="HEAD",
            as_of="2026-12-11",
            model="qwen2.5:3b",
            pr_summaries=[{"number": 42, "title": "Add polling runner", "sha": "abc1234", "ref": "pr-42"}],
        )
        self.assertEqual(set(signals), set(SIX_AGENTS))
        self.assertEqual(meta["studio_role_count"], 15)
        self.assertEqual(tuple(meta["studio_roles"]), EXPECTED_STUDIO_ROLES)
        self.assertEqual(len(meta["commit_sha"]), 40)
        for agent_name, (domain, kind, payload) in signals.items():
            spec_domain, spec_kind, in_schema, _ = SPECS[agent_name]
            self.assertEqual(domain, spec_domain)
            self.assertEqual(kind, spec_kind)
            validate(payload, in_schema)
        exec_payload = signals["executive-operations"][2]
        self.assertIs(exec_payload["demo"], False)
        self.assertEqual(exec_payload["model"], "qwen2.5:3b")
        self.assertLessEqual(len(exec_payload["transcript"]), 24000)

        with tempfile.TemporaryDirectory(prefix="agents365-sig-") as tmp:
            client = Client(tmp, "dogfood-test", "enterprise")
            try:
                domain, kind, payload = signals["personal-finance"]
                with self.assertRaises(ValueError):
                    client.publish("business", "repo-dogfood", "cross-domain", kind, payload)
                self.assertEqual(domain, "personal")
            finally:
                client.close()

    def test_rejects_state_root_inside_repository(self):
        with self.assertRaises(ValueError):
            ensure_outside_repo(REPO_ROOT / "private-state", REPO_ROOT)
        with self.assertRaises(ValueError):
            run_dogfood_once(REPO_ROOT, REPO_ROOT / "private-state")

    def test_live_loopback_ollama_six_agents_and_owner_review(self):
        with _LoopbackOllamaServer() as ollama, tempfile.TemporaryDirectory(prefix="agents365-live-") as tmp:
            summary = run_dogfood_once(
                REPO_ROOT,
                tmp,
                client_id="dogfood-live",
                ref="HEAD",
                model="qwen2.5:3b",
                as_of="2026-12-11",
            )
            self.assertEqual(summary["counts"], {"total": 6, "review": 6, "blocked": 0, "failed": 0, "rubric_passed": 6})
            self.assertEqual(
                summary["studio_counts"],
                {"version": "studio-v2", "total": 15, "review": 15, "blocked": 0, "failed": 0, "rubric_passed": 15},
            )
            self.assertEqual(tuple(summary["studio_roles"].keys()), EXPECTED_STUDIO_ROLES)
            for role in EXPECTED_STUDIO_ROLES:
                role_info = summary["studio_roles"][role]
                self.assertEqual(role_info["status"], "review")
                self.assertTrue(role_info["evaluation"]["passed"])
                self.assertEqual(role_info["output"]["role"], role)
            self.assertEqual(summary["studio_roles"]["build"]["role_status"], "blocked")
            self.assertEqual(summary["studio_roles"]["release"]["role_status"], "blocked")
            self.assertTrue(ollama.requests)
            self.assertEqual(ollama.requests[0]["model"], "qwen2.5:3b")
            self.assertIs(ollama.requests[0]["stream"], False)

            exec_info = summary["agents"]["executive-operations"]
            self.assertEqual(exec_info["status"], "review")
            self.assertTrue(exec_info["evaluation"]["passed"])
            self.assertTrue(exec_info["evaluation"]["rubric_result"]["semantic_review_required"])
            self.assertTrue(exec_info["output"]["meeting"]["accepted"])

            # Separate studio, personal, and business SQLite databases outside the repository.
            db_root = Path(tmp) / "db"
            self.assertTrue((db_root / "studio" / "state.db").is_file())
            self.assertTrue((db_root / "personal" / "state.db").is_file())
            self.assertTrue((db_root / "business" / "state.db").is_file())

            # Review bundle and CHECKPOINTS draft exist and cite exact commit SHA, model, 15 Studio roles, and pass counts.
            for key in ("html", "markdown", "checkpoint_draft", "json"):
                self.assertTrue(Path(summary["bundle_paths"][key]).is_file())
            cp_text = Path(summary["bundle_paths"]["checkpoint_draft"]).read_text(encoding="utf-8")
            md_text = Path(summary["bundle_paths"]["markdown"]).read_text(encoding="utf-8")
            html_text = Path(summary["bundle_paths"]["html"]).read_text(encoding="utf-8")
            self.assertIn(summary["metadata"]["commit_sha"], cp_text)
            self.assertIn("qwen2.5:3b", cp_text)
            self.assertIn("15/15", cp_text)
            self.assertIn("6/6", cp_text)
            self.assertIn("semantic_review_required=true", cp_text)
            for role in EXPECTED_STUDIO_ROLES:
                self.assertIn(role, cp_text)
                self.assertIn(role, md_text)
                self.assertIn(role, html_text)
                self.assertIn(STUDIO_CATALOG[role], html_text)

            # Owner explicitly reviews via client_cli.py (--accept and --no-accept).
            exec_tid = str(exec_info["task_id"])
            life_tid = str(summary["agents"]["life-management"]["task_id"])
            base_cli = [
                sys.executable,
                "client_cli.py",
                "--root",
                str(db_root),
                "--client",
                "dogfood-live",
                "--edition",
                "enterprise",
            ]
            subprocess.run(
                base_cli + ["review", "business", exec_tid, "--owner", "repo-owner", "--accept"],
                cwd=str(ORCH_DIR),
                check=True,
                stdout=subprocess.PIPE,
            )
            subprocess.run(
                base_cli + ["review", "personal", life_tid, "--owner", "repo-owner", "--no-accept"],
                cwd=str(ORCH_DIR),
                check=True,
                stdout=subprocess.PIPE,
            )
            exec_after = json.loads(
                subprocess.run(
                    base_cli + ["show", "business", exec_tid],
                    cwd=str(ORCH_DIR),
                    check=True,
                    text=True,
                    stdout=subprocess.PIPE,
                ).stdout
            )
            life_after = json.loads(
                subprocess.run(
                    base_cli + ["show", "personal", life_tid],
                    cwd=str(ORCH_DIR),
                    check=True,
                    text=True,
                    stdout=subprocess.PIPE,
                ).stdout
            )
            self.assertEqual(exec_after["status"], "succeeded")
            self.assertEqual(life_after["status"], "rejected")

    def test_ollama_offline_isolates_executive_failure(self):
        with tempfile.TemporaryDirectory(prefix="agents365-offline-") as tmp:
            summary = run_dogfood_once(
                REPO_ROOT,
                tmp,
                client_id="dogfood-offline",
                ref="HEAD",
                model="qwen2.5:3b",
                as_of="2026-12-11",
            )
            self.assertEqual(summary["counts"], {"total": 6, "review": 5, "blocked": 0, "failed": 1, "rubric_passed": 5})
            self.assertEqual(
                summary["studio_counts"],
                {"version": "studio-v2", "total": 15, "review": 15, "blocked": 0, "failed": 0, "rubric_passed": 15},
            )
            exec_info = summary["agents"]["executive-operations"]
            self.assertEqual(exec_info["status"], "failed")
            self.assertEqual(exec_info["diagnostic_error"], OLLAMA_UNAVAILABLE_ERROR)
            for name in SIX_AGENTS:
                if name == "executive-operations":
                    continue
                self.assertEqual(summary["agents"][name]["status"], "review")
                self.assertTrue(summary["agents"][name]["evaluation"]["passed"])

    def test_adapter_kill_switch_isolates_disabled_agent(self):
        with tempfile.TemporaryDirectory(prefix="agents365-kill-") as tmp:
            db_root = Path(tmp) / "db"
            client = Client(db_root, "dogfood-kill", "enterprise")
            try:
                client.domains["business"].set_adapter(
                    "executive-operations@1", False, "owner", "maintenance kill switch"
                )
            finally:
                client.close()

            summary = run_dogfood_once(
                REPO_ROOT,
                tmp,
                client_id="dogfood-kill",
                ref="HEAD",
                model="qwen2.5:3b",
                as_of="2026-12-11",
            )
            self.assertEqual(summary["counts"], {"total": 6, "review": 5, "blocked": 1, "failed": 0, "rubric_passed": 5})
            self.assertEqual(summary["agents"]["executive-operations"]["status"], "blocked")
            for name in SIX_AGENTS:
                if name == "executive-operations":
                    continue
                self.assertEqual(summary["agents"][name]["status"], "review")

    def test_poll_once_deduplicates_unchanged_commit(self):
        with tempfile.TemporaryDirectory(prefix="agents365-poll-") as tmp:
            db_root = Path(tmp) / "db"
            client = Client(db_root, "dogfood-poll", "enterprise")
            try:
                client.domains["business"].set_adapter(
                    "executive-operations@1", False, "owner", "fast poll dedup test"
                )
            finally:
                client.close()

            first = poll_once(
                REPO_ROOT,
                tmp,
                client_id="dogfood-poll",
                ref="HEAD",
                do_fetch=False,
            )
            self.assertEqual(len(first), 1)
            second = poll_once(
                REPO_ROOT,
                tmp,
                client_id="dogfood-poll",
                ref="HEAD",
                do_fetch=False,
            )
            self.assertEqual(second, [])

    def test_cloud_model_tags_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Cloud or remote"):
            require_local_model("qwen2.5:cloud")
        with self.assertRaisesRegex(ValueError, "Cloud or remote"):
            run_dogfood_once(REPO_ROOT, "/tmp/agents365-cloud-model", model="gpt-oss:cloud")
        for tag in ("gpt-oss:120b-cloud", "qwen3-coder:480b-cloud", "deepseek-v3.1:671b-cloud"):
            with self.assertRaisesRegex(ValueError, "Cloud or remote"):
                require_local_model(tag)
        with self.assertRaisesRegex(ValueError, "Cloud or remote"):
            run_dogfood_once(REPO_ROOT, "/tmp/agents365-sized-cloud-model", model="gpt-oss:120b-cloud")
        self.assertEqual(require_local_model("qwen2.5:3b"), "qwen2.5:3b")
        self.assertEqual(require_local_model("gpt-oss:120b"), "gpt-oss:120b")
        self.assertIn("Cloud or remote", CLOUD_MODEL_ERROR)

    def test_missing_ref_file_does_not_fall_back_to_working_tree(self):
        dirty = REPO_ROOT / "docs/engineering/DECISIONS.md"
        self.assertTrue(dirty.is_file())
        self.assertEqual(_read_repo_file(REPO_ROOT, "HEAD", "docs/engineering/DOES_NOT_EXIST.md"), "")

    def test_failed_executive_run_is_not_marked_processed(self):
        with tempfile.TemporaryDirectory(prefix="agents365-retry-") as tmp:
            first = poll_once(REPO_ROOT, tmp, client_id="dogfood-retry", ref="HEAD", do_fetch=False)
            self.assertEqual(len(first), 1)
            self.assertEqual(first[0]["agents"]["executive-operations"]["status"], "failed")
            second = poll_once(REPO_ROOT, tmp, client_id="dogfood-retry", ref="HEAD", do_fetch=False)
            self.assertEqual(len(second), 1)


if __name__ == "__main__":
    unittest.main()
