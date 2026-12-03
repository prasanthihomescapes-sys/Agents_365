import copy
import json
import unittest
from pathlib import Path

from core import fingerprint
from studio_application_gate import ApplicationBlocked, LIVE, REVIEW, VERSION, assess

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "a" * 40


class ApplicationGateTests(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads((ROOT / "docs/engineering/agents365-application-contract.json").read_text())
        self.pin = fingerprint(self.contract)
        self.receipts = {gate: self.receipt(gate, source, "isolated_review") for gate, source in REVIEW.items()}
        self.pins = {gate: fingerprint(value) for gate, value in self.receipts.items()}

    def receipt(self, gate, source, mode):
        return {
            "version": VERSION, "application": self.contract["application"], "contract_sha256": self.pin,
            "commit": COMMIT, "gate": gate, "issuer": source, "mode": mode, "artifact_sha256": "b" * 64,
            "issued_at": 10, "expires_at": 20, "passed": True,
            "case_ids": self.contract["acceptance_cases"] if gate in (
                "application_evals", "live_application_acceptance") else [],
        }

    def result(self, **updates):
        args = {"contract": self.contract, "contract_pin": self.pin, "commit": COMMIT,
                "receipts": self.receipts, "trusted_pins": self.pins, "now": 11}
        return assess(**{**args, **updates})

    def test_offline_review_proof_does_not_authorize_production(self):
        out = self.result()
        self.assertEqual(out["status"], "review_ready")
        self.assertEqual(out["production_status"], "blocked")
        self.assertEqual(out["production_blockers"], list(LIVE))
        self.assertFalse(out["release_authorized"])
        for check in out["checks"]:
            if check["gate"] in LIVE:
                self.assertEqual(check["missing_evidence"], ["evidence_receipt", "independently_retained_receipt_pin"])

    def test_absent_review_evidence_and_pin_are_declared(self):
        del self.receipts["architecture"]
        del self.pins["observability"]
        out = self.result()
        self.assertEqual(out["review_blockers"], ["architecture", "observability"])
        checks = {c["gate"]: c for c in out["checks"]}
        self.assertEqual(checks["architecture"]["missing_evidence"], ["evidence_receipt"])
        self.assertEqual(checks["observability"]["missing_evidence"], ["independently_retained_receipt_pin"])

    def test_evidence_cannot_transfer_between_apps_or_commits(self):
        for field, value in (("application", "other_app"), ("commit", "0" * 40)):
            with self.subTest(field=field):
                changed = {**self.receipts["architecture"], field: value}
                out = self.result(receipts={**self.receipts, "architecture": changed},
                                  trusted_pins={**self.pins, "architecture": fingerprint(changed)})
                self.assertEqual(out["checks"][0]["reason"], "evidence_scope_mismatch")
                self.assertFalse(out["authorized"])

    def test_builder_cannot_be_verifier_or_release_owner(self):
        for role in ("independent_verifier", "release_owner"):
            changed = copy.deepcopy(self.contract)
            changed["roles"][role] = changed["roles"]["builder"]
            with self.assertRaisesRegex(ApplicationBlocked, "invalid_or_conflicting_role_handoffs"):
                self.result(contract=changed, contract_pin=fingerprint(changed))

    def test_application_can_add_specialist_but_cannot_bypass_core_roles(self):
        changed = copy.deepcopy(self.contract)
        changed["roles"]["data_policy"] = "application_data_specialist"
        changed["handoffs"].remove(["architect", "builder"])
        changed["handoffs"].extend([["architect", "data_policy"], ["data_policy", "builder"]])
        out = self.result(contract=changed, contract_pin=fingerprint(changed), receipts={}, trusted_pins={})
        self.assertEqual(out["status"], "review_blocked")
        for invalid_edge in (["builder", "release_owner"], ["data_policy", "architect"]):
            forged = {**changed, "handoffs": [*changed["handoffs"], invalid_edge]}
            with self.assertRaisesRegex(ApplicationBlocked, "invalid_or_conflicting_role_handoffs"):
                self.result(contract=forged, contract_pin=fingerprint(forged))

    def test_untrusted_digest_source_and_acceptance_cases_are_rejected(self):
        edits = [
            ({"artifact_sha256": "c" * 64}, False, "receipt_provenance_unverified"),
            ({"issuer": "draft-only-builder"}, True, "wrong_evidence_source_or_mode"),
            ({"case_ids": self.contract["acceptance_cases"][:-1]}, True, "application_acceptance_cases_mismatch"),
        ]
        for changes, rehash, reason in edits:
            with self.subTest(reason=reason):
                name = "application_evals"
                changed = {**self.receipts[name], **changes}
                pin = fingerprint(changed) if rehash else self.pins[name]
                out = self.result(receipts={**self.receipts, name: changed}, trusted_pins={**self.pins, name: pin})
                self.assertIn(name, out["review_blockers"])
                self.assertEqual(next(c["reason"] for c in out["checks"] if c["gate"] == name), reason)

    def test_fixture_evidence_cannot_fill_a_live_gate(self):
        gate = "production_access"
        row = self.receipt(gate, LIVE[gate], "isolated_review")
        out = self.result(receipts={**self.receipts, gate: row}, trusted_pins={**self.pins, gate: fingerprint(row)})
        self.assertIn(gate, out["production_blockers"])
        self.assertEqual(next(c["reason"] for c in out["checks"] if c["gate"] == gate), "wrong_evidence_source_or_mode")

    def test_expiry_and_explicit_required_failure_cannot_be_overridden(self):
        out = self.result(now=20)
        self.assertEqual(out["review_blockers"], list(REVIEW))
        self.assertEqual(out["checks"][0]["reason"], "evidence_not_current")
        failed = {**self.receipts["governed_learning"], "passed": False}
        out = self.result(receipts={**self.receipts, "governed_learning": failed},
                          trusted_pins={**self.pins, "governed_learning": fingerprint(failed)})
        self.assertEqual(out["review_blockers"], ["governed_learning"])

    def test_all_hypothetical_live_receipts_still_do_not_execute_or_authorize_release(self):
        rows = {**self.receipts, **{gate: self.receipt(gate, src, "production") for gate, src in LIVE.items()}}
        out = self.result(receipts=rows, trusted_pins={gate: fingerprint(value) for gate, value in rows.items()})
        self.assertEqual(out["production_status"], "ready_for_external_release_decision")
        self.assertFalse(out["deployment_performed"])
        self.assertFalse(out["release_authorized"])

    def test_contract_itself_needs_independently_retained_pin(self):
        with self.assertRaises(ApplicationBlocked) as blocked:
            self.result(contract_pin=None)
        self.assertEqual(blocked.exception.outcome()["missing_evidence"], ["application_contract_pin"])
        self.assertFalse(blocked.exception.outcome()["release_authorized"])
        changed = {**self.contract, "learning_mode": "automatic_promotion"}
        with self.assertRaisesRegex(ApplicationBlocked, "application_effects_or_learning_not_allowed"):
            self.result(contract=changed, contract_pin=fingerprint(changed))


if __name__ == "__main__":
    unittest.main()
