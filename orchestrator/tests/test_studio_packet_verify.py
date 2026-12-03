import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core import fingerprint
from engineering_roles import LEGACY_VERSION, ROLES, normalize, outputs
from engineering_studio import run_studio, sample_brief
from studio_packet_verify import InvalidPacket, MAX_BYTES, load_packet, verify_packet

ROOT = Path(__file__).resolve().parents[1]


class VerifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        intake = normalize("Record a patch digest", "Maintenance", "Verify exported packets offline.",
                           "Valid evidence passes\nReject altered results")
        cls.custom = run_studio(cls.root, intake)
        cls.fixture = run_studio(cls.root, sample_brief(), sample=True)

    def test_valid_custom_and_fixture_report_correct_mode(self):
        one = verify_packet(self.custom)
        two = verify_packet(self.fixture, fingerprint(self.fixture))
        self.assertEqual(one["status"], "internal_consistency_verified")
        self.assertFalse(one["fixture_verified"])
        self.assertEqual(two["status"], "anchored_integrity_verified")
        self.assertTrue(two["fixture_verified"])
        self.assertEqual(two["roles_verified"], len(ROLES))
        self.assertFalse(two["release_authorized"])

    def test_legacy_packet_remains_verifiable_without_new_roles(self):
        legacy = run_studio(self.root, self.custom["request"], version=LEGACY_VERSION)
        self.assertEqual(verify_packet(legacy, fingerprint(legacy))["roles_verified"], 11)
        self.assertNotEqual(legacy["job_id"], self.custom["job_id"])
        packet = copy.deepcopy(self.custom)
        packet["roles"][0]["evidence"]["rule_version"] = LEGACY_VERSION
        with self.assertRaises(InvalidPacket):
            verify_packet(packet)

    def test_changed_role_or_receipt_fails(self):
        for field in ("result", "receipt", "lineage", "role"):
            with self.subTest(field=field):
                packet = copy.deepcopy(self.custom)
                row = packet["roles"][2]
                if field == "result":
                    row["evidence"]["result"]["summary"] = "An unsupported claim"
                elif field == "receipt":
                    row["receipt_sha256"] = "f" * 64
                elif field == "lineage":
                    row["evidence"]["prior_receipts"][0] = "f" * 64
                else:
                    row["evidence"]["role"] = "qa"
                with self.assertRaises(InvalidPacket):
                    verify_packet(packet)

    def test_recomputed_receipts_still_fail_independent_anchor(self):
        packet = copy.deepcopy(self.custom)
        prior = []
        for index, row in enumerate(packet["roles"]):
            ev = row["evidence"]
            if index == 0:
                ev["plan_digest"] = "f" * 64
            ev["prior_receipts"] = prior.copy()
            payload = {"job": packet["job_id"], "request": packet["request"], "sample": False,
                       "fixture_digest": None, "previous": prior.copy()}
            ev["input_digest"] = fingerprint(payload)
            ev["result"] = outputs(ev["role"], payload)
            ev["output_digest"] = fingerprint(ev["result"])
            row["receipt_sha256"] = fingerprint(ev)
            prior.append(row["receipt_sha256"])
        self.assertEqual(verify_packet(packet)["status"], "internal_consistency_verified")
        with self.assertRaisesRegex(InvalidPacket, "Trusted packet digest"):
            verify_packet(packet, fingerprint(self.custom))

    def test_release_claim_and_mislabeled_execution_are_rejected(self):
        packet = copy.deepcopy(self.custom)
        packet["release_authorized"] = True
        with self.assertRaisesRegex(InvalidPacket, "unauthorized release"):
            verify_packet(packet)
        packet = copy.deepcopy(self.custom)
        packet["status"] = "fixture_ready_for_owner_review"
        with self.assertRaisesRegex(InvalidPacket, "state"):
            verify_packet(packet)

    def test_rehashed_wrong_fixture_behavior_is_rejected(self):
        packet = copy.deepcopy(self.fixture)
        fixture = packet["fixture"]
        fixture["patch"] = fixture["patch"].replace("units * unit_cents", "units + unit_cents")
        import hashlib
        fixture["patch_sha256"] = hashlib.sha256(fixture["patch"].encode()).hexdigest()
        packet["fixture_digest"] = fingerprint(fixture)
        with self.assertRaisesRegex(InvalidPacket, "Fixture patch verification"):
            verify_packet(packet)

    def test_forged_boolean_fixture_observation_is_rejected(self):
        packet = copy.deepcopy(self.fixture)
        packet["fixture"]["checks"][1]["actual"] = False
        with self.assertRaisesRegex(InvalidPacket, "observations"):
            verify_packet(packet)

    def test_json_parser_rejects_duplicates_non_finite_and_oversize(self):
        path = self.root / "fault.json"
        for invalid in (b'{"role": 1, "role": 2}', b'{"value": NaN}', b" " * (MAX_BYTES + 1)):
            path.write_bytes(invalid)
            with self.assertRaises(InvalidPacket):
                load_packet(path)

    def test_cli_reports_anchored_pass_and_wrong_digest_failure(self):
        path = self.root / "custom.json"
        path.write_text(json.dumps(self.custom), encoding="utf-8")
        command = [sys.executable, str(ROOT / "studio_packet_verify.py"), str(path), "--expected-digest"]
        run = subprocess.run(command + [fingerprint(self.custom)], capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["status"], "anchored_integrity_verified")
        rejected = subprocess.run(command + ["0" * 64], capture_output=True, text=True, timeout=15)
        self.assertEqual(rejected.returncode, 1)
        self.assertEqual(rejected.stdout, "")
        self.assertIn("Trusted packet digest", rejected.stderr)

    def test_studio_ui_shows_the_verifiable_digest(self):
        from unittest.mock import patch
        from streamlit.testing.v1 import AppTest
        with patch.dict("os.environ", {"AGENTS365_STUDIO_HOME": str(self.root)}):
            app = AppTest.from_file(str(ROOT.parent / "studio_app.py"), default_timeout=30).run()
            app.button[1].click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any(code.value == fingerprint(self.fixture) for code in app.code))


if __name__ == "__main__":
    unittest.main()
