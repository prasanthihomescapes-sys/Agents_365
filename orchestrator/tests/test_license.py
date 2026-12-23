"""Adopted proprietary license and historical CC0 archive."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class LicenseTests(unittest.TestCase):
    def test_root_license_is_adopted_prasyn_proprietary(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("Prasyn Technologies Proprietary License", text)
        self.assertIn("authorized project owner has adopted these terms", text)
        self.assertNotIn("Prospective Proprietary License (candidate)", text)
        self.assertNotIn("CC0 1.0 Universal", text.splitlines()[0])
        self.assertIn("LICENSES/CC0-1.0.txt", text)

    def test_historical_cc0_archive_is_preserved(self):
        archive = (ROOT / "LICENSES" / "CC0-1.0.txt").read_text(encoding="utf-8")
        self.assertTrue(archive.startswith("Creative Commons Legal Code"))
        self.assertIn("CC0 1.0 Universal", archive)
        notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("Prasyn Technologies", notice)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Prasyn Technologies proprietary license", readme)
        governance = (ROOT / "docs" / "IP_GOVERNANCE.md").read_text(encoding="utf-8")
        self.assertIn("Adoption status: ADOPTED.", governance)


if __name__ == "__main__":
    unittest.main()
