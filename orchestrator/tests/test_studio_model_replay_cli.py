import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_builder_handoff import bounded_git, prepare_builder
from studio_work_order import draft

SCRIPT = Path(__file__).resolve().parents[1] / "studio_model_replay_cli.py"
TARGET = "orchestrator/replay_cli_probe.py"
DIFF = (f"diff --git a/{TARGET} b/{TARGET}\nnew file mode 100644\n--- /dev/null\n+++ b/{TARGET}\n"
        "@@ -0,0 +1 @@\n+STUDIO_REPLAY = True\n")


class ReplayCLI(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        bounded_git(self.repo, "init", "--quiet")
        bounded_git(self.repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
        bounded_git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "--allow-empty", "-qm", "base")
        brief = normalize("Replay CLI proof", "New feature", "Draft an offline patch.", "Stay within the approved path.")
        packet = run_studio(self.root / "ledger", brief)
        order = draft(self.repo, packet, fingerprint(packet), [TARGET], 1800)
        child = prepare_builder(self.repo, packet, order["work_order"], order["work_order_sha256"], [TARGET])
        for key, value in (("packet", packet), ("order", order), ("child", child)):
            (self.root / key).write_text(json.dumps(value))
        self.shared = [*(str(self.root / key) for key in ("packet", "order", "child")),
                       "--repo", str(self.repo), "--approved-order-digest", order["work_order_sha256"],
                       "--approved-contract-digest", child["contract_sha256"]]
        self.plan = self.call("prepare", "--format", "openai_direct", "--model", "synthetic-test",
                              "--max-completion-tokens", "256")
        (self.root / "plan").write_text(json.dumps(self.plan))
        self.response = self.root / "response"

    def call(self, mode, *args, code=0):
        r = subprocess.run([sys.executable, str(SCRIPT), mode, *self.shared, *args],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def stage(self, sha, *, code=0, plan_pin=None):
        return self.call("run", "--plan", str(self.root / "plan"),
                         "--approved-plan-digest", plan_pin or self.plan["plan_sha256"],
                         "--response", str(self.response), "--response-sha256", sha,
                         "--jobs-root", str(self.root / "jobs"), code=code)

    def response_data(self, **msg):
        message = {"role": "assistant", "content": json.dumps({"unified_diff": DIFF}), **msg}
        return json.dumps({"model": "synthetic-test", "choices": [{"finish_reason": "stop", "message": message}]}).encode()

    def test_prepare_stage_and_repeat_from_actual_command(self):
        self.assertFalse(self.plan["plan"]["network_authorized"])
        self.assertNotIn(str(self.repo), self.plan["plan"]["request_json"])
        raw = self.response_data()
        self.response.write_bytes(raw)
        sha = hashlib.sha256(raw).hexdigest()
        first, again = self.stage(sha), self.stage(sha)
        self.assertEqual(first["status"], "offline_candidate_ready_for_review")
        self.assertFalse(first["provider_called"])
        self.assertFalse(first["release_authorized"])
        self.assertTrue(again["adapter_output_reused"])
        self.assertTrue(again["reused_staged_candidate"])
        self.assertEqual(first["dispatch_sha256"], again["dispatch_sha256"])
        self.assertEqual(bounded_git(first["candidate_path"], "show", f":{TARGET}"), b"STUDIO_REPLAY = True\n")
        self.assertEqual(bounded_git(self.repo, "status", "--porcelain"), b"")

    def test_lists_missing_and_nonfile_inputs_without_disclosing_locations(self):
        (self.root / "packet").unlink()
        (self.root / "child").unlink()
        (self.root / "child").mkdir()
        result = self.stage("0" * 64, code=1)
        self.assertEqual(result["reason"], "missing_or_unverified_inputs")
        self.assertEqual(result["missing_evidence"], ["packet", "response"])
        self.assertEqual(result["unreadable_evidence"], ["child_contract"])
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertFalse(result["release_authorized"])
        self.assertFalse((self.root / "jobs").exists())

    def test_missing_changed_or_refused_response_and_bad_plan_leave_no_candidate(self):
        self.assertEqual(self.stage("0" * 64, code=1)["reason"], "response_file_or_pin_missing")
        raw = self.response_data()
        self.response.write_bytes(raw)
        self.assertEqual(self.stage("0" * 64, code=1)["reason"], "response_bytes_unverified")
        sha = hashlib.sha256(raw).hexdigest()
        self.assertEqual(self.stage(sha, code=1, plan_pin="0" * 64)["reason"], "replay_plan_unverified")
        for raw, reason in ((self.response_data(refusal="declined"), "non_patch_output"),
                            (self.response_data(content='{"unified_diff":"no"}'), "patch_bytes_invalid")):
            self.response.write_bytes(raw)
            self.assertEqual(self.stage(hashlib.sha256(raw).hexdigest(), code=1)["reason"], reason)
        self.assertFalse((self.root / "jobs").exists())
