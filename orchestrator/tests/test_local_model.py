"""Local-only Ollama model guard across Studio and executive entry points."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from domain_workers import executive
from local_model import CLOUD_MODEL_ERROR, require_local_model
from repo_signals import build_domain_signals
from signal_bus import Client
from worker_entry import meeting

ROOT = Path(__file__).resolve().parents[2]
REMOTE_TAGS = (
    "qwen2.5:cloud",
    "gpt-oss:cloud",
    "gpt-oss:120b-cloud",
    "qwen3-coder:480b-cloud",
    "deepseek-v3.1:671b-cloud",
    "QWEN2.5:CLOUD",
    "https://ollama.com/library/qwen2.5",
    "library/qwen2.5:3b",
)
LOCAL_TAGS = ("qwen2.5:3b", "gpt-oss:120b")


class LocalModelGuardTests(unittest.TestCase):
    def test_require_local_model_rejects_remote_and_cloud_tags(self):
        for tag in REMOTE_TAGS:
            with self.subTest(tag=tag):
                with self.assertRaisesRegex(ValueError, "Cloud or remote"):
                    require_local_model(tag)
        for tag in LOCAL_TAGS:
            self.assertEqual(require_local_model(tag), tag)
        self.assertIn("Cloud or remote", CLOUD_MODEL_ERROR)

    def test_executive_operations_rejects_cloud_model(self):
        payload = {
            "transcript": "Maya: We approved the pilot for three stores.",
            "demo": False,
            "as_of": "2026-11-28",
            "model": "gpt-oss:120b-cloud",
        }
        with self.assertRaisesRegex(ValueError, "Cloud or remote"):
            executive(payload)

    def test_legacy_meeting_adapter_rejects_cloud_model(self):
        with self.assertRaisesRegex(ValueError, "Cloud or remote"):
            meeting({"transcript": "Maya: We approved the pilot.", "demo": False, "model": "qwen2.5:cloud"})

    def test_client_publish_rejects_cloud_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp, "guard", "enterprise")
            try:
                with self.assertRaisesRegex(ValueError, "Cloud or remote"):
                    client.publish(
                        "business",
                        "owner",
                        "cloud-model",
                        "executive.meeting",
                        {
                            "transcript": "Maya: We approved the pilot for three stores.",
                            "demo": False,
                            "as_of": "2026-11-28",
                            "model": "gpt-oss:120b-cloud",
                        },
                    )
            finally:
                client.close()

    def test_repo_signals_reject_cloud_model(self):
        with self.assertRaisesRegex(ValueError, "Cloud or remote"):
            build_domain_signals(ROOT, model="qwen2.5:cloud")

    def test_legacy_cli_rejects_cloud_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "meeting.txt"
            transcript.write_text("Maya: We approved the pilot for three stores.\n", encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "orchestrator" / "cli.py"),
                    "--client",
                    "guard",
                    "--db",
                    str(Path(tmp) / "state.db"),
                    "submit",
                    "--file",
                    str(transcript),
                    "--model",
                    "gpt-oss:cloud",
                ],
                cwd=str(ROOT / "orchestrator"),
                capture_output=True,
                text=True,
            )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Cloud or remote", proc.stderr + proc.stdout)

    def test_meeting_cli_rejects_cloud_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "meeting.txt"
            transcript.write_text("Maya: We approved the pilot for three stores.\n", encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "meeting-to-action" / "agent.py"),
                    "--file",
                    str(transcript),
                    "--model",
                    "qwen2.5:cloud",
                ],
                cwd=str(ROOT / "meeting-to-action"),
                capture_output=True,
                text=True,
            )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Cloud or remote", proc.stderr + proc.stdout)

    def test_chain_transport_rejects_cloud_model_before_network(self):
        sys.path.insert(0, str(ROOT / "meeting-to-action"))
        from chain import extract_items, local_transport

        with patch("chain.build_opener") as opener:
            with self.assertRaisesRegex(ValueError, "Cloud or remote"):
                local_transport(None, "gpt-oss:120b-cloud", {})
            opener.assert_not_called()
        with self.assertRaisesRegex(ValueError, "Cloud or remote"):
            extract_items("Maya: hello", [], {}, "qwen2.5:cloud")


if __name__ == "__main__":
    unittest.main()
