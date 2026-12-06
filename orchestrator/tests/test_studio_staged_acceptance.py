from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engineering_roles import normalize
from engineering_studio import run_studio
from studio_staged_acceptance import staged_acceptance_view


class StagedAcceptanceTests(unittest.TestCase):
    def test_partial_and_stale_evidence_stays_missing_for_exact_staged_candidate(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            packet = run_studio(root / "ledger", normalize("Accept changes", "Maintenance",
                "Record scoped outcomes", "Shows the candidate check.\nPreserves human approval."))
            qa = {"profile": "studio-unit", "release_authorized": False, "test_suite_passed": True,
                  "builder_receipt_sha256": "a" * 64, "snapshot_sha256": "b" * 64, "capsule_sha256": "c" * 64,
                  "output_sha256": "d" * 64, "candidate_sha256": "e" * 64}
            record = {"receipt_sha256": qa["builder_receipt_sha256"],
                      "receipt": {"candidate_sha256": qa["candidate_sha256"]},
                      "work_order": {"repository": "prasanthihomescapes-sys/Agents_365"}}
            release = {"status": "ready_for_human_review", "steps": {"operations": {"outcome": "reconciled"}},
                       "builder_receipt_sha256": record["receipt_sha256"], "release_authorized": False}
            initial = staged_acceptance_view(record, packet, release, qa)
            self.assertEqual([r["outcome"] for r in initial["criteria"]], ["missing", "missing"])
            self.assertFalse(initial["all_criteria_evidenced_as_passed"])

            document = initial["template"]
            document["candidate_commit"] = "a" * 40
            document["source"] = {"run_id": 10, "run_attempt": 2, "job_id": 20, "job_log_sha256": "f" * 64}
            first, other = document["results"]
            first.update(outcome="passed", check="test_candidate_check")
            other.update(outcome="passed", check="test_human_approval")
            document["results"] = [first]
            path = root / "acceptance.json"

            def read(report, run=qa, pin=None):
                data = json.dumps(report).encode()
                path.write_bytes(data)
                return staged_acceptance_view(record, packet, release, run, path, pin or sha256(data).hexdigest())

            partial = read(document)
            self.assertEqual(partial["status"], "operator_pinned")
            self.assertEqual([r["outcome"] for r in partial["criteria"]], ["passed", "missing"])
            self.assertFalse(partial["all_criteria_evidenced_as_passed"])
            self.assertEqual(partial["evidence"]["run_attempt"], 2)

            document["results"].append(other)
            complete = read(document)
            self.assertTrue(complete["all_criteria_evidenced_as_passed"])
            self.assertFalse(complete["acceptance_authorized"])
            self.assertFalse(complete["release_authorized"])
            self.assertFalse(read(document, {**qa, "test_suite_passed": False})["all_criteria_evidenced_as_passed"])

            bad_candidate = deepcopy(document)
            bad_candidate["staged_qa"]["candidate_sha256"] = "1" * 64
            bad_criterion = deepcopy(document)
            bad_criterion["results"][0]["requirement_sha256"] = "1" * 64
            for view in (read(bad_candidate), read(bad_criterion), read(document, pin="1" * 64),
                         read(document, {**qa, "snapshot_sha256": "2" * 64})):
                self.assertEqual(view["status"], "unverifiable")
                self.assertEqual([r["outcome"] for r in view["criteria"]], ["missing", "missing"])
                self.assertFalse(view["all_criteria_evidenced_as_passed"])

            with self.assertRaises(ValueError):
                staged_acceptance_view(record, packet, {**release, "steps": {"operations": {"outcome": "missing"}}}, qa)
