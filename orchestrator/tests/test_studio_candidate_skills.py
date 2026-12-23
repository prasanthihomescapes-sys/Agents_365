"""Use real staged Git blobs without executing any candidate source."""
import difflib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch as mock_patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_builder_handoff import bounded_git, prepare_builder, stage_builder_patch
from studio_candidate_preview import prepare_record
from studio_candidate_skills import APPLICATION, candidate_quality, data_result, ux_result
from studio_delivery_skills import ci, infrastructure, network, security
from studio_review_skills import docs, review
from studio_work_order import draft

UI = "studio_app.py"
DATA = "docs/events.json"
BASE_UI = "import streamlit as st\nst.text_input('Contact name')\n"
BASE_DATA = '{"event":"opened"}\n'


class StudioCandidateSkillTests(unittest.TestCase):
    def test_changed_streamlit_labels_and_data_shapes(self):
        self.assertIsNone(ux_result("foo.py", b"", b"print('hello')"))
        base = b'import streamlit as st\nst.button("")\n'
        result = ux_result(UI, base, base + b'st.text_input("   ")\nst.checkbox("Confirmed")\n')
        self.assertEqual(result["findings"], [{"code": "new_control_missing_label", "path": UI, "line": 3}])
        self.assertEqual(ux_result(UI, b"", b'import streamlit as st\nst.button(label="Open")\n')["findings"], [])
        self.assertTrue(data_result(APPLICATION, b'{"name":"not a contract"}')["findings"])
        self.assertTrue(data_result("docs/events.json", b'{"id":1,"id":2}')["findings"])
        self.assertTrue(data_result("docs/events.jsonl", b'{"id":1}\nnot-json')["findings"])
        self.assertEqual(data_result("docs/events.csv", b"event,number\nopened,1\n")["findings"], [])
        self.assertEqual(data_result("docs/events.csv", b"event,number\nopened\n")["findings"],
                         [{"code": "csv_row_width_mismatch", "path": "docs/events.csv", "line": 2}])

    def test_both_skills_read_only_exact_candidate_and_fail_before_qa(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "source"
            (repo / "docs").mkdir(parents=True)
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin",
                        "https://github.com/prasanthihomescapes-sys/Agents_365.git")
            for path, text in ((UI, BASE_UI), (DATA, BASE_DATA)):
                (repo / path).write_text(text)
            bounded_git(repo, "add", "--", UI, DATA)
            bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "approved local baseline")
            packet = run_studio(root / "ledger", normalize("UX and Data proof", "Bug fix",
                "Check the exact staged controls and event payload.", "Catch unlabeled controls and duplicate keys."))
            for ok, ui, data in [(False, BASE_UI + "st.button('')\n", '{"event":"a","event":"b"}\n'),
                                 (True, BASE_UI + "st.button('Submit')\n", '{"event":"submitted"}\n')]:
                order = draft(repo, packet, fingerprint(packet), [UI, DATA], 1800 if ok else 1799)
                pin = order["work_order_sha256"]
                child = prepare_builder(repo, packet, order["work_order"], pin, [UI, DATA])
                patch = ""
                for path, before, after in ((UI, BASE_UI, ui), (DATA, BASE_DATA, data)):
                    patch += f"diff --git a/{path} b/{path}\n"
                    patch += "".join(difflib.unified_diff(before.splitlines(keepends=True),
                        after.splitlines(keepends=True), fromfile=f"a/{path}", tofile=f"b/{path}"))
                staged = stage_builder_patch(repo, root / "jobs", packet, order["work_order"], pin,
                            child["contract"], child["contract_sha256"], patch.encode())
                record = json.loads(prepare_record(packet, order, staged, pin, staged["receipt_sha256"]))
                quality = candidate_quality(record, packet, langgraph=False)
                self.assertEqual(quality["candidate_sha256"], record["receipt"]["candidate_sha256"])
                self.assertEqual(quality["builder_receipt_sha256"], record["receipt_sha256"])
                self.assertEqual([x["skill"] for x in quality["checks"]],
                                 ["ux.streamlit-control-labels@1", "data.structured-artifact-validation@1",
                                  "infrastructure.container-base-pins@1", "network.container-exposure-delta@1",
                                  "security.redacted-credential-scan@1", "ci.syntax-and-dependency-lock@1",
                                  "review.python-public-definitions@1", "docs.staged-local-links@1"])
                self.assertEqual([x["status"] for x in quality["checks"]],
                                 ["passed" if ok else "failed"] * 2 + ["not_applicable"] * 2 + ["passed"] * 3 + ["not_applicable"])
                self.assertEqual(quality["blocks_qa"], not ok)
                self.assertFalse(quality["release_authorized"])
                self.assertEqual(bounded_git(repo, "status", "--porcelain"), b"")
                staged_file = Path(staged["candidate_path"]) / UI
                staged_file.write_text("changed after approval\n")
                with self.assertRaises(ValueError):
                    candidate_quality(record, packet, langgraph=False)


    def test_actual_auth_diff_adds_required_evidence_without_expanding_scope(self):
        path = "orchestrator/auth.py"
        baseline = "def permitted(active):\n    if not active:\n        return False\n    return True\n"
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "source"
            (repo / "orchestrator").mkdir(parents=True)
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
            (repo / path).write_text(baseline)
            (repo / "README.md").write_text("# README\n")
            bounded_git(repo, "add", "--", path, "README.md")
            bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "approved auth source")
            # Intake explicitly does not identify this as security work.
            def candidate(allowed, after, title):
                # Distinct tickets, not two patches on the same approved child contract.
                packet = run_studio(root / "ledger", normalize(title, "Maintenance",
                    "Update a small Python module.", "The agreed outcome remains unchanged."))
                order = draft(repo, packet, fingerprint(packet), [allowed], 1800)
                pin = order["work_order_sha256"]
                child = prepare_builder(repo, packet, order["work_order"], pin, [allowed])
                delta = f"diff --git a/{path} b/{path}\n" + "".join(difflib.unified_diff(
                    baseline.splitlines(keepends=True), after.splitlines(keepends=True),
                    fromfile=f"a/{path}", tofile=f"b/{path}"))
                staged = stage_builder_patch(repo, root / "jobs", packet, order["work_order"], pin,
                                             child["contract"], child["contract_sha256"], delta.encode())
                return json.loads(prepare_record(packet, order, staged, pin, staged["receipt_sha256"])), packet

            ok, packet = candidate(path, baseline + "\n# Clarify the contract.\n", "Python maintenance")
            local = candidate_quality(ok, packet, langgraph=False)
            self.assertEqual(local, candidate_quality(ok, packet, langgraph=True))
            route = local["diff_review"]
            self.assertEqual(route["files"][0]["path"], path)
            self.assertEqual(route["files"][0]["surfaces"], ["authorization"])
            self.assertEqual(route["files"][0]["required_roles"], ["build_systems", "code_review", "security"])
            self.assertFalse(route["missing"])
            self.assertFalse(route["release_authorized"])
            self.assertFalse(local["blocks_qa"])
            security_file = next(row for row in local["checks"] if row["role"] == "security")["files"][0]
            self.assertEqual(route["files"][0]["after_blob"], security_file["blob_oid"])
            self.assertEqual(security_file["diff_review"]["removed_guard_count"], 0)
            with mock_patch("studio_candidate_skills.review", return_value=None):
                missing = candidate_quality(ok, packet, langgraph=True)
                self.assertEqual(missing["diff_review"]["missing"], [{"path": path, "role": "code_review"}])
                self.assertTrue(missing["blocks_qa"])

            blocked, blocked_packet = candidate(path, "def permitted(active):\n    return True\n", "Check rejected change")
            quality = candidate_quality(blocked, blocked_packet, langgraph=True)
            self.assertTrue(quality["blocks_qa"])
            self.assertIn("authorization_denial_guard_changed_or_removed", json.dumps(quality["checks"]))
            with self.assertRaises(ValueError):
                candidate("README.md", baseline + "\n# Outside the approved scope.\n", "Check denied scope")
            self.assertFalse(bounded_git(repo, "status", "--porcelain"))

    def test_four_defensive_tools_observe_changed_artifacts_without_executing(self):
        docker = "orchestrator/Dockerfile"
        pinned = b"FROM local/python@sha256:" + b"a" * 64 + b" AS base\nFROM base\n"
        self.assertEqual(infrastructure(docker, b"", pinned)["findings"], [])
        unpinned = b"FROM\tpython:latest\n"
        self.assertEqual(infrastructure(docker, b"", unpinned)["findings"][0]["code"], "new_unpinned_container_base")
        self.assertFalse(infrastructure(docker, unpinned, unpinned + b"LABEL foo=bar\n")["findings"])
        exposed = pinned + b"EXPOSE 8080\n"
        self.assertEqual(network(docker, pinned, exposed)["findings"][0]["code"],
                         "new_container_exposure_or_host_network")
        self.assertFalse(network(docker, exposed, exposed + b"LABEL foo=bar\n")["findings"])

        synthetic = b"gh" + b"p_" + b"z" * 40
        detected = security("docs/example.txt", b"retained\n", b"retained\n" + synthetic)
        self.assertEqual(detected["findings"][0]["code"], "new_credential_like_material_redacted")
        self.assertNotIn(synthetic.decode(), json.dumps(detected))
        self.assertEqual(security("docs/example.txt", synthetic, synthetic)["findings"], [])
        self.assertFalse(ci(UI, b"", b"raise RuntimeError('must not execute')")["findings"])
        self.assertTrue(ci(UI, b"", b"return 1")["findings"])
        lock = "orchestrator/requirements-ci.lock"
        self.assertFalse(ci(lock, b"", b"demo==1.0 --hash=sha256:" + b"a" * 64 + b"\n")["findings"])
        self.assertTrue(ci(lock, b"", b"demo>=1.0\n")["findings"])

    def test_review_flags_removed_public_python_definitions_without_importing(self):
        before = b"def current(): pass\ndef _internal(): pass\nclass Public: pass\n"
        after = b"raise RuntimeError('must not run')\nasync def current(): pass\n"
        result = review(UI, before, after)
        self.assertEqual(result["findings"], [
            {"code": "public_definition_removed", "path": UI, "definition": "Public"}])

    def test_docs_validate_new_inline_and_reference_targets_only(self):
        before = b"[Legacy](missing.md)\n"
        after = before + (b"[Source](../orchestrator/tool.py#usage)\n[External](https://example.invalid/)\n"
                          b"[reference]: new%20guide.md\n[Outside](../../missing.py)\n"
                          b"```md\n[Example](not-an-actual-link.md)\n```\n")
        targets = {"orchestrator/tool.py", "docs/new guide.md"}
        result = docs("docs/readme.md", before, after, targets.__contains__)
        self.assertEqual(result["findings"], [
            {"code": "new_local_doc_target_missing", "path": "docs/readme.md", "line": 5}])
