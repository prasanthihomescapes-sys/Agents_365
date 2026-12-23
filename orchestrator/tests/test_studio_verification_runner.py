import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_verification_runner import (
    DockerRunner, MAX_OUTPUT, RunnerError, docker_args, prepare, run, safe_path,
)
from studio_work_order import REPOSITORY, draft

APPROVED = "orchestrator/example.py"
IMAGE = "sha256:" + "3" * 64


class VerificationRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store = tempfile.TemporaryDirectory()
        cls.addClassCleanup(store.cleanup)
        brief = normalize("Check a candidate safely", "Maintenance", "Verify patched sources in isolation.",
                          "Reject stale approvals\nVerify isolated candidate bytes")
        cls.packet = run_studio(Path(store.name), brief)

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.repo = self.root / "repo"
        (self.repo / "orchestrator").mkdir(parents=True)
        self.git("init", "-q")
        self.git("remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
        (self.repo / APPROVED).write_text("base = 1\n")
        (self.repo / ".gitignore").write_text("scratch.txt\n")
        self.git("add", ".")
        self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], timeout=10, text=True)

    def commit(self):
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture")

    def stage_approved(self, value="candidate = 2\n"):
        (self.repo / APPROVED).write_text(value)
        self.git("add", "--", APPROVED)

    def order_and_capsule(self, profile="syntax"):
        order = draft(self.repo, self.packet, fingerprint(self.packet), [APPROVED], 180)
        self.stage_approved()
        capsule = prepare(self.repo, self.packet, order["work_order"], order["work_order_sha256"],
                          IMAGE, profile)
        return order["work_order"], capsule["capsule"], capsule["capsule_sha256"]

    def test_plan_to_snapshot_uses_only_pinned_staged_blobs(self):
        order, capsule, digest = self.order_and_capsule()
        backend = Mock()
        (self.repo / "scratch.txt").write_text("ignored local file")

        def verify(snapshot, image, profile, seconds):
            self.assertEqual((snapshot / APPROVED).read_text(), "candidate = 2\n")
            self.assertFalse((snapshot / ".git").exists())
            self.assertFalse((snapshot / "scratch.txt").exists())
            self.assertEqual((image, profile), (IMAGE, "syntax"))
            self.assertGreater(seconds, 0)
            return {"exit_code": 0, "output_sha256": hashlib.sha256(b"ok").hexdigest(),
                    "output_bytes": 2}

        backend.run.side_effect = verify
        checked = run(self.repo, self.packet, order, capsule, digest, backend=backend)
        backend.ensure_image.assert_called_once_with(IMAGE)
        self.assertEqual(checked["status"], "verification_passed")
        self.assertFalse(checked["test_suite_passed"])
        self.assertFalse(checked["release_authorized"])

    def test_changed_candidate_or_policy_never_starts_runner(self):
        order, capsule, digest = self.order_and_capsule()
        backend = Mock()
        with patch("studio_verification_runner.MAX_SECONDS", 60):
            with self.assertRaisesRegex(RunnerError, "changed after approval"):
                run(self.repo, self.packet, order, capsule, digest, backend=backend)
        self.stage_approved("candidate = 3\n")
        with self.assertRaisesRegex(RunnerError, "changed after approval"):
            run(self.repo, self.packet, order, capsule, digest, backend=backend)
        backend.ensure_image.assert_not_called()
        backend.run.assert_not_called()

    def test_missing_or_changed_approval_does_not_start(self):
        order, capsule, digest = self.order_and_capsule()
        with patch("studio_verification_runner.DockerRunner") as backend:
            with self.assertRaisesRegex(RunnerError, "digest does not match"):
                run(self.repo, self.packet, order, capsule, "0" * 64)
            capsule["image_id"] = "sha256:" + "a" * 64
            with self.assertRaisesRegex(RunnerError, "digest does not match"):
                run(self.repo, self.packet, order, capsule, digest)
        backend.assert_not_called()

    def test_no_docker_is_a_blocker_not_host_execution(self):
        order, capsule, digest = self.order_and_capsule()
        with patch("studio_verification_runner.shutil.which", return_value=None), \
                patch("studio_verification_runner.export") as exporter:
            with self.assertRaisesRegex(RunnerError, "Isolated runner unavailable"):
                run(self.repo, self.packet, order, capsule, digest)
        exporter.assert_not_called()

    def test_packet_cannot_supply_tag_or_arbitrary_command(self):
        order = draft(self.repo, self.packet, fingerprint(self.packet), [APPROVED], 180)
        self.stage_approved()
        with self.assertRaisesRegex(RunnerError, "full local Docker image ID"):
            prepare(self.repo, self.packet, order["work_order"], order["work_order_sha256"],
                    "python:latest", "syntax")
        with self.assertRaisesRegex(RunnerError, "Unknown verification profile"):
            prepare(self.repo, self.packet, order["work_order"], order["work_order_sha256"],
                    IMAGE, "shell")

    def test_symlink_and_credential_paths_fail_closed(self):
        for filename in ("orchestrator/../outside", ".git/config", ".env", "docs/key.pem"):
            with self.subTest(filename=filename), self.assertRaises(RunnerError):
                safe_path(filename)
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "link").symlink_to("../orchestrator/example.py")
        self.git("add", "docs")
        self.commit()
        order, capsule, digest = self.order_and_capsule()
        backend = Mock()
        with self.assertRaisesRegex(RunnerError, "link, submodule"):
            run(self.repo, self.packet, order, capsule, digest, backend=backend)
        backend.run.assert_not_called()

    def test_locked_down_docker_arguments(self):
        args = docker_args(Path("/tmp/sample/snapshot"), IMAGE, "test-name", "studio-unit")
        for flag in ("--pull=never", "--network=none", "--rm", "--read-only", "--cap-drop=ALL",
                     "--security-opt=no-new-privileges", "--user=65534:65534", "--no-healthcheck",
                     "--memory=512m", "--cpus=1.0", "--pids-limit=96", "--log-driver=none"):
            self.assertIn(flag, args)
        self.assertEqual(args.count("--mount"), 1)
        self.assertIn("type=bind,src=/tmp/sample/snapshot,dst=/candidate,readonly", args)
        self.assertIn("-i", args)
        self.assertNotIn("--privileged", args)
        self.assertTrue(args[-1].startswith("import sys,unittest;"))

    def test_full_studio_profile_names_all_required_modules(self):
        args = docker_args(Path("/tmp/sample/snapshot"), IMAGE, "test-name", "studio-unit")
        code = args[-1]
        compile(code, "<fixed Studio profile>", "exec")
        for module in ("test_coding_pilot.py", "test_engineering_studio.py", "test_studio_packet_verify.py",
                       "test_studio_work_order.py", "test_studio_verification_runner.py"):
            self.assertIn(module, code)
        self.assertIn("not result.skipped", code)
        self.assertIn("s.countTestCases()", code)

    def test_dogfood_uses_a_fixed_offline_profile_with_negative_cases(self):
        args = docker_args(Path("/tmp/sample/snapshot"), IMAGE, "test-name", "studio-dogfood")
        code = args[-1]
        compile(code, "<fixed dogfood profile>", "exec")
        self.assertIn("--network=none", args)
        self.assertIn("/candidate/orchestrator/studio_ci_evidence_summary.py", code)
        self.assertIn("blocked_missing_evidence", code)
        self.assertIn("blocked_invalid_evidence", code)
        self.assertIn("'release_authorized':False", code)

    def test_boundary_probe_is_fixed_and_credential_free(self):
        args = docker_args(Path("/tmp/sample/snapshot"), IMAGE, "test-name", "boundary-smoke")
        source = args[-1]
        compile(source, "<fixed boundary smoke>", "exec")
        for marker in ("AGENTS365_SMOKE_SENTINEL", "NoNewPrivs", "socket.if_nameindex",
                       "/var/run/docker.sock", "ST_RDONLY"):
            self.assertIn(marker, source)
        self.assertIn("-i", args)
        self.assertNotIn("-e", args)

    def test_failed_test_is_never_a_pass(self):
        order, capsule, digest = self.order_and_capsule("studio-unit")
        backend = Mock()
        backend.run.return_value = {"exit_code": 1, "output_sha256": "a" * 64, "output_bytes": 0}
        checked = run(self.repo, self.packet, order, capsule, digest, backend=backend)
        self.assertEqual(checked["status"], "verification_failed")
        self.assertFalse(checked["test_suite_passed"])

    def test_process_timeout_and_output_cap_trigger_cleanup(self):
        for code, time_limit, phrase in (
            ("import time; time.sleep(5)", 0.1, "deadline"),
            (f"import sys; sys.stdout.write('x' * ({MAX_OUTPUT}+1)); sys.stdout.flush()", 3, "output"),
        ):
            with self.subTest(phrase=phrase):
                runner = object.__new__(DockerRunner)
                # Harmless local child to exercise the I/O controller only.
                runner.prefix, runner.env = [sys.executable, "-c", code], {}
                with patch.object(runner, "cleanup") as cleanup:
                    with self.assertRaisesRegex(RunnerError, phrase):
                        runner.run(self.root, IMAGE, "syntax", time_limit)
                    cleanup.assert_called_once()


if __name__ == "__main__":
    unittest.main()
