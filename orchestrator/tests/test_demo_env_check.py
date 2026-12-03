import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_demo_env.py"
BLOCKING_SETTINGS = (
    ("AGENTS365_INFERENCE_KEY", "sensitive-test-marker"),
    ("AGENTS365_LIVE_ENABLED", "1"),
    ("AGENTS365_QUOTA_CONFIRMED", "1"),
    ("AGENTS365_PERSISTENT_LEDGER_CONFIRMED", "1"),
)


class DemoEnvCheckTests(unittest.TestCase):
    def run_check(self, env):
        return subprocess.run(
            [sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True
        )

    def test_inactive_configuration(self):
        for env in ({}, {"AGENTS365_INFERENCE_KEY": "", "AGENTS365_LIVE_ENABLED": "0"}):
            with self.subTest(env=env):
                self.assertEqual(self.run_check(env).returncode, 0)

    def test_each_active_setting_fails_without_disclosing_values(self):
        for name, value in BLOCKING_SETTINGS:
            with self.subTest(name=name):
                result = self.run_check({name: value})
                self.assertEqual(result.returncode, 1)
                self.assertIn(name, result.stderr)
                self.assertNotIn("sensitive-test-marker", result.stdout + result.stderr)

    def test_release_entry_point_stops_before_any_workload(self):
        with tempfile.TemporaryDirectory() as directory:
            evidence_path = Path(directory) / "release-evidence.json"
            bootstrap_env = {
                name: os.environ[name]
                for name in ("PATH", "SYSTEMROOT")
                if name in os.environ
            }
            for name, value in BLOCKING_SETTINGS:
                with self.subTest(name=name):
                    evidence_path.unlink(missing_ok=True)
                    result = subprocess.run(
                        [sys.executable, str(SCRIPT.with_name("release_check.py"))],
                        cwd=directory,
                        env={**bootstrap_env, name: value, "RELEASE_EVIDENCE": str(evidence_path)},
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(name, result.stderr)
                    evidence = evidence_path.read_text(encoding="utf-8")
                    self.assertEqual(json.loads(evidence)["stages"], {"deterministic_config": "failed"})
                    self.assertNotIn("sensitive-test-marker", result.stdout + result.stderr + evidence)
