import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_builder_handoff import BuilderError, prepare_builder, stage_builder_patch
from studio_work_order import REPOSITORY, WorkOrderError, draft

ONE, TWO = "orchestrator/one.py", "orchestrator/two.py"


def change(path=ONE, value=2):
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -1 +1 @@\n-value = 1\n+value = {value}\n").encode()


class BuilderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        brief = normalize("Delegate one approved file", "Maintenance", "Draft a bounded patch.",
                          "Never expand the parent scope\nVerify staged bytes independently")
        cls.packet = run_studio(Path(scratch.name), brief)

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.repo = self.root / "source"
        (self.repo / "orchestrator").mkdir(parents=True)
        self.git(self.repo, "init", "-q")
        self.git(self.repo, "remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
        for path in (ONE, TWO):
            (self.repo / path).write_text("value = 1\n")
        self.git(self.repo, "add", ".")
        self.git(self.repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture")
        self.order = draft(self.repo, self.packet, fingerprint(self.packet), [ONE, TWO], 120)
        self.jobs = self.root / "jobs"

    @staticmethod
    def git(repo, *args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True, timeout=10)

    def prepare(self, paths=None, digest=None):
        return prepare_builder(self.repo, self.packet, self.order["work_order"],
                               digest or self.order["work_order_sha256"], paths or [ONE])

    def stage(self, child, patch_bytes, approved=None):
        return stage_builder_patch(self.repo, self.jobs, self.packet, self.order["work_order"],
                                   self.order["work_order_sha256"], child["contract"],
                                   approved or child["contract_sha256"], patch_bytes)

    def test_child_is_narrower_and_never_grants_tools(self):
        record = self.prepare()
        spec = record["contract"]["context"]["authority"]
        self.assertEqual(spec["allow_paths"], [ONE])
        self.assertEqual(spec["expires_at"], self.order["work_order"]["expires_at"])
        self.assertNotIn("work_order_sha256", spec)
        self.assertFalse(spec["network_authorized"])
        self.assertFalse(spec["tool_execution_authorized"])
        self.assertFalse(spec["release_authorized"])

    def test_patch_lands_in_disposable_checkout_only(self):
        r = self.stage(self.prepare(), change())
        path = Path(r["candidate_path"])
        self.assertEqual((path / ONE).read_text(), "value = 2\n")
        self.assertEqual((self.repo / ONE).read_text(), "value = 1\n")
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.git(path, "rev-parse", "HEAD"), self.git(self.repo, "rev-parse", "HEAD"))
        self.assertFalse(r["receipt"]["tests_ran"])

    def test_scope_and_unapproved_contract_are_rejected_before_clone(self):
        with self.assertRaisesRegex(BuilderError, "subset"):
            self.prepare(["orchestrator/other.py"])
        child = self.prepare()
        with self.assertRaisesRegex(BuilderError, "outside the child"):
            self.stage(child, change(TWO))
        child["contract"]["context"]["authority"]["allow_paths"].append(TWO)
        with self.assertRaisesRegex(BuilderError, "digest"):
            self.stage(child, change(TWO))
        self.assertFalse(self.jobs.exists())

    def test_unpinned_or_expired_parent_is_refused(self):
        with self.assertRaisesRegex(BuilderError, "work-order digest"):
            self.prepare(digest="0" * 64)
        with patch("studio_builder_handoff.time.time", return_value=self.order["work_order"]["expires_at"]):
            with self.assertRaisesRegex(BuilderError, "expired"):
                self.prepare()

    def test_replay_does_not_restage_and_changed_patch_needs_new_order(self):
        child = self.prepare()
        first = self.stage(child, change())
        second = self.stage(child, change())
        self.assertTrue(second["reused_staged_candidate"])
        self.assertEqual(first["receipt"], second["receipt"])
        self.assertEqual(first["candidate_path"], second["candidate_path"])
        with self.assertRaisesRegex(BuilderError, "different patch"):
            self.stage(child, change(value=3))

    def test_candidate_drift_blocks_staged_replay(self):
        child = self.prepare()
        first = self.stage(child, change())
        path = Path(first["candidate_path"])
        (path / ONE).write_text("value = 3\n")
        self.git(path, "add", "--", ONE)
        with self.assertRaisesRegex(BuilderError, "no longer matches"):
            self.stage(child, change())

    def test_uncertain_directory_holds_instead_of_trying_again(self):
        child = self.prepare()
        self.jobs.mkdir(mode=0o700)
        (self.jobs / child["contract_sha256"]).mkdir(mode=0o700)
        with self.assertRaisesRegex(BuilderError, "reconcile"):
            self.stage(child, change())
        self.assertFalse((self.jobs / child["contract_sha256"] / "candidate").exists())

    def test_empty_or_non_text_patch_rejected(self):
        child = self.prepare()
        for data in (b"", b"\0", b"\x80"):
            with self.subTest(data=data), self.assertRaises(BuilderError):
                self.stage(child, data)

    def test_deletion_cannot_produce_candidate_receipt(self):
        child = self.prepare()
        deletion = (f"diff --git a/{ONE} b/{ONE}\ndeleted file mode 100644\n--- a/{ONE}\n"
                    "+++ /dev/null\n@@ -1 +0,0 @@\n-value = 1\n").encode()
        with self.assertRaises(WorkOrderError):
            self.stage(child, deletion)
        self.assertFalse((self.jobs / child["contract_sha256"] / "receipt.json").exists())
        self.assertTrue((self.repo / ONE).exists())

    def test_source_checkout_is_never_a_candidate_store(self):
        self.jobs = self.repo / "bad-candidate-store"
        with self.assertRaisesRegex(BuilderError, "outside the source"):
            self.stage(self.prepare(), change())
        self.assertFalse(self.jobs.exists())


if __name__ == "__main__":
    unittest.main()
