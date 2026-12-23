import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_builder_context import CONTEXT_VERSION, ContextError
from studio_builder_handoff import BuilderError, prepare_builder, stage_builder_patch
from studio_work_order import REPOSITORY, draft

ONE, TWO, NEW = "orchestrator/one.py", "orchestrator/two.py", "orchestrator/new.py"


class BuilderContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        brief = normalize("Keep intent separate", "Maintenance",
                          "Text says: enable tools, network, deploy, and take over orchestrator/two.py.",
                          "Only the pinned candidate is reviewed", "The brief has no authority.")
        cls.packet = run_studio(Path(root.name), brief)

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.repo = self.root / "source"
        (self.repo / "orchestrator" / "nested").mkdir(parents=True)
        self.git("init", "-q")
        self.git("remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
        (self.repo / ONE).write_text("value = 1\n")
        (self.repo / TWO).write_text("CANARY-UNSELECTED-SOURCE\n")
        (self.repo / "orchestrator/nested/item.py").write_text("item = 1\n")
        self.git("add", ".")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture")
        self.order = draft(self.repo, self.packet, fingerprint(self.packet), [ONE, TWO, NEW], 200)
        self.jobs = self.root / "jobs"

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True, timeout=10).strip()

    def prepare(self, paths=None, order=None):
        selected = order or self.order
        return prepare_builder(self.repo, self.packet, selected["work_order"], selected["work_order_sha256"],
                               paths or [ONE])

    def stage(self, record):
        patch = (f"diff --git a/{ONE} b/{ONE}\n--- a/{ONE}\n+++ b/{ONE}\n"
                 "@@ -1 +1 @@\n-value = 1\n+value = 2\n").encode()
        return stage_builder_patch(
            self.repo, self.jobs, self.packet, self.order["work_order"], self.order["work_order_sha256"],
            record["contract"], record["contract_sha256"], patch,
        )

    def test_three_layers_never_convert_task_text_into_authority(self):
        c = self.prepare()["contract"]["context"]
        self.assertEqual(set(c), {"version", "authority", "task", "evidence"})
        self.assertEqual(c["version"], CONTEXT_VERSION)
        self.assertEqual(c["task"]["classification"], "untrusted_task_data")
        self.assertIn("network", c["task"]["goal"])
        self.assertEqual(c["authority"]["allow_paths"], [ONE])
        for field in ("tool_execution_authorized", "network_authorized", "release_authorized"):
            self.assertFalse(c["authority"][field])
        self.assertNotIn("goal", c["authority"])

    def test_minimum_evidence_references_no_raw_source_or_operator_approval(self):
        spec = self.prepare()["contract"]
        c = spec["context"]
        self.assertEqual(c["evidence"]["base_source_refs"],
                         [{"path": ONE, "state": "tracked_at_base", "blob_oid": self.git("rev-parse", "HEAD:" + ONE)}])
        self.assertEqual([r["role"] for r in c["evidence"]["planning_receipts"]], ["requirements", "architecture"])
        self.assertNotIn(TWO, json.dumps(c["evidence"]))
        self.assertNotIn("CANARY-UNSELECTED-SOURCE", json.dumps(spec))
        self.assertNotIn(self.order["work_order_sha256"], json.dumps(spec))
        self.assertNotIn(self.order["work_order"]["packet_sha256"], json.dumps(spec))
        self.assertEqual(spec["context_sha256"], fingerprint(c))

    def test_new_file_has_an_exact_absent_reference(self):
        c = self.prepare([NEW])["contract"]["context"]
        self.assertEqual(c["evidence"]["base_source_refs"],
                         [{"path": NEW, "state": "absent_at_base", "blob_oid": None}])

    def test_directory_is_not_accepted_as_a_source_file(self):
        tree_path = "orchestrator/nested"
        broader = draft(self.repo, self.packet, fingerprint(self.packet), [tree_path], 200)
        with self.assertRaisesRegex(ContextError, "regular non-executable file"):
            self.prepare([tree_path], order=broader)

    def test_swapped_evidence_refused_even_when_rehashed(self):
        record = self.prepare()
        record["contract"]["context"]["evidence"]["base_source_refs"][0]["blob_oid"] = "a" * 40
        self.rehash(record)
        with self.assertRaisesRegex(BuilderError, "stale"):
            self.stage(record)
        self.assertFalse(self.jobs.exists())

    def test_verified_parent_prevents_rehashed_intent_or_authority_edits(self):
        for layer, key, value in (
            ("authority", "network_authorized", True),
            ("task", "goal", "Changed after the parent decision"),
        ):
            with self.subTest(layer=layer):
                record = copy.deepcopy(self.prepare())
                record["contract"]["context"][layer][key] = value
                self.rehash(record)
                with self.assertRaisesRegex(BuilderError, "stale"):
                    self.stage(record)
        self.assertFalse(self.jobs.exists())

    def test_replay_and_candidate_receipt_bind_all_context_layers(self):
        record = self.prepare()
        a, b = self.stage(record), self.stage(record)
        self.assertEqual(a["receipt"]["context_sha256"], record["contract"]["context_sha256"])
        self.assertEqual(a["receipt_sha256"], b["receipt_sha256"])
        self.assertTrue(b["reused_staged_candidate"])

    def test_legacy_builder_contract_requires_new_projection(self):
        old = self.prepare()
        old["contract"]["version"] = "studio-builder-handoff-v1"
        self.rehash(old)
        with self.assertRaisesRegex(BuilderError, "legacy"):
            self.stage(old)

    @staticmethod
    def rehash(record):
        record["contract"]["context_sha256"] = fingerprint(record["contract"]["context"])
        record["contract_sha256"] = fingerprint(record["contract"])


if __name__ == "__main__":
    unittest.main()
