import subprocess
import sys
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_demo_env.py"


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
        for name, value in (
            ("AGENTS365_INFERENCE_KEY", "sensitive-test-marker"),
            ("AGENTS365_LIVE_ENABLED", "1"),
            ("AGENTS365_QUOTA_CONFIRMED", "1"),
            ("AGENTS365_PERSISTENT_LEDGER_CONFIRMED", "1"),
        ):
            with self.subTest(name=name):
                result = self.run_check({name: value})
                self.assertEqual(result.returncode, 1)
                self.assertIn(name, result.stderr)
                self.assertNotIn("sensitive-test-marker", result.stdout + result.stderr)
