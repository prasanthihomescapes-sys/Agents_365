import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_packet_verify import InvalidPacket
from studio_work_order import REPOSITORY, WorkOrderError, check, draft

ROOT = Path(__file__).resolve().parents[1]
APPROVED = "orchestrator/example.py"


class WorkOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store = tempfile.TemporaryDirectory()
        cls.addClassCleanup(store.cleanup)
        req = normalize("Test patch scope", "Maintenance", "Check explicit file boundaries.",
                        "Allow an in-scope regular file\nReject staged out-of-scope changes")
        cls.packet = run_studio(Path(store.name), req)
        cls.anchor = fingerprint(cls.packet)

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
        (self.repo / "orchestrator").mkdir()
        (self.repo / APPROVED).write_text("base = True\n")
        (self.repo / "orchestrator/other.py").write_text("other = True\n")
        self.git("add", ".")
        self.commit("initial")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], timeout=10, text=True).strip()

    def commit(self, message):
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "core.hooksPath=/dev/null", "commit", "-qm", message)

    def order(self):
        return draft(self.repo, self.packet, self.anchor, [APPROVED], 120, now=1000)

    def stage(self, path=APPROVED, value="candidate = True\n"):
        (self.repo / path).write_text(value)
        self.git("add", "--", path)

    def verify(self, result, now=1001):
        return check(self.repo, self.packet, result["work_order"], result["work_order_sha256"], now=now)

    def test_valid_scope_yields_repeatable_blob_receipt_without_authority(self):
        order = self.order()
        self.stage()
        receipt = self.verify(order)
        self.assertEqual(receipt, self.verify(order))
        self.assertEqual(receipt["status"], "staged_scope_matches_for_review")
        self.assertEqual([change["path"] for change in receipt["observed"]], [APPROVED])
        self.assertFalse(receipt["tests_ran"])
        self.assertFalse(receipt["release_authorized"])
        self.assertEqual(self.git("rev-parse", "HEAD"), order["work_order"]["base_commit"])

    def test_wrong_digest_or_mutated_order_rejected(self):
        order = self.order()
        self.stage()
        with self.assertRaisesRegex(WorkOrderError, "does not match"):
            check(self.repo, self.packet, order["work_order"], "0" * 64, now=1001)
        order["work_order"]["allow_paths"].append("orchestrator/other.py")
        with self.assertRaisesRegex(WorkOrderError, "does not match"):
            self.verify(order)

    def test_expired_and_future_orders_rejected(self):
        order = self.order()
        self.stage()
        for now in (999, 1120):
            with self.subTest(now=now), self.assertRaisesRegex(WorkOrderError, "expired"):
                self.verify(order, now)

    def test_wrong_checkout_origin_or_commit_rejected(self):
        order = self.order()
        self.git("remote", "set-url", "origin", "https://github.com/example/other.git")
        with self.assertRaisesRegex(WorkOrderError, "origin"):
            self.verify(order)
        self.git("remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
        self.stage()
        self.commit("not the approved revision")
        with self.assertRaisesRegex(WorkOrderError, "commit or tree"):
            self.verify(order)

    def test_out_of_scope_or_unstaged_work_rejected(self):
        order = self.order()
        self.stage()
        self.stage("orchestrator/other.py")
        with self.assertRaisesRegex(WorkOrderError, "outside the approved scope"):
            self.verify(order)
        self.git("reset", "-q", "HEAD", "--", "orchestrator/other.py")
        with self.assertRaisesRegex(WorkOrderError, "unstaged"):
            self.verify(order)

    def test_empty_patch_and_deletion_rejected(self):
        order = self.order()
        with self.assertRaisesRegex(WorkOrderError, "No staged patch"):
            self.verify(order)
        self.git("rm", "-q", "--", APPROVED)
        with self.assertRaisesRegex(WorkOrderError, "regular files"):
            self.verify(order)

    def test_credential_names_hidden_paths_and_dirty_draft_rejected(self):
        for path in ("orchestrator/.env", ".github/workflows/main.yml", "docs/../repo", "orchestrator/token.pem"):
            with self.subTest(path=path), self.assertRaises(WorkOrderError):
                draft(self.repo, self.packet, self.anchor, [path], 30)
        self.stage()
        with self.assertRaisesRegex(WorkOrderError, "clean checkout"):
            self.order()

    def test_wrong_packet_does_not_pass(self):
        order = self.order()
        self.stage()
        different = copy.deepcopy(self.packet)
        different["request"]["goal"] = "Altered brief"
        with self.assertRaises(InvalidPacket):
            check(self.repo, different, order["work_order"], order["work_order_sha256"], now=1001)

    def test_cli_round_trip(self):
        packet = self.root / "packet.json"
        order = self.root / "order.json"
        packet.write_text(json.dumps(self.packet))
        cmd = [sys.executable, str(ROOT / "studio_work_order.py")]
        result = subprocess.run(cmd + ["draft", str(packet), "--repo", str(self.repo),
                                "--packet-digest", self.anchor, "--allow-path", APPROVED],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        order.write_text(result.stdout)
        self.stage()
        check_result = subprocess.run(cmd + ["check", str(packet), str(order), "--repo", str(self.repo),
                                      "--approved-order-digest", json.loads(result.stdout)["work_order_sha256"]],
                                      capture_output=True, text=True, timeout=15)
        self.assertEqual(check_result.returncode, 0, check_result.stderr)
        self.assertEqual(json.loads(check_result.stdout)["observed"][0]["path"], APPROVED)


if __name__ == "__main__":
    unittest.main()
