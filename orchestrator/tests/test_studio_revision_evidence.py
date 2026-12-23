from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import fingerprint
from studio_revision_evidence import BINDING, CYCLE, build_report, main, verify_report


def cycle(label):
    return {key: fingerprint([label, key]) for key in CYCLE}


class StudioRevisionEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.source = cycle("source")
        self.revised = cycle("revision")
        self.lineage = {key: self.source[key] for key in BINDING}
        self.lineage.update({key: fingerprint(key) for key in ("draft_sha256", "feedback_sha256")})
        self.packet = {"request": {"revision_source": self.lineage}}
        with patch("studio_revision_evidence.witness", return_value=self.revised):
            self.report, self.pin = build_report(self.source, None, None, self.packet)

    def test_independent_verifier_needs_a_separate_digest_and_grants_no_authority(self):
        result = verify_report(self.report, self.pin)
        self.assertEqual(result["status"], "anchored_linkage_verified")
        self.assertFalse(result["patch_rechecked"])
        self.assertIs(result["execution_authorized"], False)
        self.assertIs(result["release_authorized"], False)
        tampered = {**self.report, "revision": {**self.revised, "patch_sha256": fingerprint("different patch")}}
        with self.assertRaisesRegex(ValueError, "does not match"):
            verify_report(tampered, self.pin)
        with self.assertRaisesRegex(ValueError, "separately retained"):
            verify_report(self.report, None)

    def test_missing_swapped_and_reused_source_evidence_blocks(self):
        cases = [
            ({**self.report, "lineage": None}, "Missing"),
            ({**self.report, "source": cycle("wrong source")}, "does not match the source"),
            ({**self.report, "revision": {**self.revised, "work_order_sha256": self.source["work_order_sha256"]}},
             "reuses"),
            ({**self.report, "source": {**self.source, "candidate_path": "/private/path"}}, "malformed"),
            ({**self.report, "release_authorized": True}, "authorizing"),
        ]
        for value, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                verify_report(value, fingerprint(value))
        with self.assertRaisesRegex(ValueError, "Source cycle witness is missing"):
            build_report(None, None, None, self.packet)

    def test_cli_rejects_missing_and_malformed_file_without_a_success_result(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "proof.json"
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(main([str(path), "--expected-digest", self.pin]), 1)
                path.write_text('{"duplicate":0,"duplicate":1}')
                self.assertEqual(main([str(path), "--expected-digest", self.pin]), 1)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("file is missing", err.getvalue())
            self.assertIn("Duplicate JSON field", err.getvalue())
            path.write_text(json.dumps(self.report))
            with redirect_stdout(out):
                self.assertEqual(main([str(path), "--expected-digest", self.pin]), 0)
            self.assertEqual(json.loads(out.getvalue())["evidence_sha256"], self.pin)
