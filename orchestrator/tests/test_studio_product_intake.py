from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from core import fingerprint
from engineering_roles import ROLES, normalize
from engineering_studio import run_studio
from studio_product_intake import intake_receipt, main


class ProductIntakeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.request = normalize("Review ledger", "New feature", "Summarize synthetic results",
                                 "Count successful runs\nPreserve missing outcomes")
        self.pin = fingerprint(self.request)
        self.packet = run_studio(self.root, self.request, langgraph=True)

    def receipt(self, **kwargs):
        return intake_receipt(kwargs.get("root", self.root), kwargs.get("packet", self.packet),
                              requirements_sha256=kwargs.get("pin", self.pin))

    def test_real_short_form_and_cli_emit_task_bound_read_only_receipt(self):
        row = self.receipt()
        self.assertEqual(row["status"], "ready_for_build_review")
        self.assertEqual(row["requirements_sha256"], self.pin)
        self.assertEqual([r["role"] for r in row["roles"]], list(ROLES))
        self.assertEqual(len({r["assigned_skill"] for r in row["roles"]}), 15)
        self.assertTrue(all("@" in r["assigned_skill"] and not r["assigned_skill_executed"]
                            for r in row["roles"]))
        self.assertTrue(all(r["planning_receipt_sha256"] == p["receipt_sha256"]
                            for r,p in zip(row["roles"], self.packet["roles"])))
        self.assertEqual([r["requirement_sha256"] for r in row["criteria"]],
                         [fingerprint(x) for x in self.request["criteria"]])
        self.assertTrue(all(c["status"] == "not_run" for c in row["criteria"]))
        self.assertTrue(next(r for r in row["roles"] if r["role"] == "build")["blockers"])
        self.assertIn("approved_executor", row["missing"])
        self.assertFalse(row["execution_authorized"] or row["release_authorized"])
        self.assertEqual(row["receipt_sha256"], fingerprint({k:v for k,v in row.items()
                                                             if k != "receipt_sha256"}))
        path = self.root / "packet.json"
        path.write_text(json.dumps(self.packet))
        out = StringIO()
        with redirect_stdout(out):
            code = main([str(path), "--root", str(self.root), "--requirements-sha256", self.pin])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue()), row)

    def test_incomplete_intake_names_missing_fields_without_execution(self):
        incomplete = {**self.request, "goal": " ", "criteria": []}
        row = self.receipt(packet={**self.packet, "request": incomplete}, pin=fingerprint(incomplete))
        self.assertEqual(row["missing"], ["goal", "criteria"])
        self.assertEqual(row["status"], "blocked")
        self.assertFalse(row["execution_authorized"])

    def test_changed_requirements_rehashed_tampering_and_missing_ledger_hold(self):
        changed = deepcopy(self.packet)
        changed["request"]["goal"] = "Different product"
        bad = deepcopy(self.packet)
        bad["roles"][-1]["evidence"]["result"]["status"] = "fixture_complete"
        bad["roles"][-1]["receipt_sha256"] = fingerprint(bad["roles"][-1]["evidence"])
        missing = self.root / "not-created"
        for args, why in (({"pin": None}, "trusted_requirements_digest"),
                          ({"packet": changed}, "matching_requirements"),
                          ({"packet": bad}, "matching_verified_packet"),
                          ({"packet": {**self.packet, "release_authorized": True}}, "matching_verified_packet"),
                          ({"root": missing}, "verified_planning_ledger")):
            with self.subTest(why=why):
                row = self.receipt(**args)
                self.assertEqual(row["status"], "blocked")
                self.assertIn(why, row["missing"])
                self.assertFalse(row["execution_authorized"] or row["release_authorized"])
                self.assertNotIn("roles", row)
        self.assertFalse(missing.exists())
