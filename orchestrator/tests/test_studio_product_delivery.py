"""Synthetic verifier tests. The positive fixture does not attest a real Docker run."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from core import fingerprint
from studio_product_delivery import QA_SKILL, RELEASE_SKILLS, ROLES, SKILLS, checkpoint, main


def pin(label):
    return sha256(label.encode()).hexdigest()


def encode(obj):
    return json.dumps(obj).encode()


def fixture():
    builder, candidate = pin("builder"), pin("candidate")
    qa = {"qa_skill": QA_SKILL, "runtime": "local_docker_only", "profile": "studio-unit",
          "status": "verification_passed", "test_suite_passed": True, "release_authorized": False,
          "exit_code": 0, "output_bytes": 400, "output_sha256": pin("output"),
          "snapshot_sha256": pin("snapshot"), "capsule_sha256": pin("capsule"), "image_id": "sha256:" + pin("image"),
          "candidate_sha256": candidate, "builder_receipt_sha256": builder}
    steps = {k: {"skill": skill, "outcome": "reconciled" if k == "operations" else "ready_for_human_review"}
             for k, skill in RELEASE_SKILLS.items()}
    outputs = {"build": builder, "qa": fingerprint(qa), **{k: fingerprint(v) for k, v in steps.items()}}
    roles = {k: {"skill": v, "output_sha256": outputs.get(k, pin(k))} for k, v in SKILLS.items()}
    return {"version": "studio-team-dogfood-v1", "routing": "langgraph", "status": "ready_for_human_review",
            "base_commit": "a" * 40, "candidate_sha256": candidate, "builder_receipt_sha256": builder,
            "builder_reused_exact_receipt": True, "release_authorized": False, "unobserved_roles": [],
            "observed_roles": roles, "isolated_qa": qa,
            "release_review": {"steps": steps, "builder_receipt_sha256": builder, "release_authorized": False,
                               "status": "ready_for_human_review"},
            "offline_worker_ticket": {"status": "ready_for_human_review", "release_authorized": False,
                "candidate_sha256": pin("first"), "patch_sha256": pin("first-patch"),
                "dependent_queue": {"status": "unblocked_after_verified_qa", "release_authorized": False,
                    "prerequisite": pin("first-request"), "dependent": pin("second-request"), "proof_sha256": pin("first-proof"),
                    "followup": {"status": "ready_for_human_review", "observed_roles": sorted(ROLES),
                                 "release_authorized": False, "candidate_sha256": pin("second"),
                                 "patch_sha256": pin("second-patch"), "snapshot_sha256": pin("second-snapshot"),
                                 "receipt_sha256": pin("second-proof")}}}}


def review(report, **overrides):
    raw = encode(report)
    opts = dict(report_sha256=sha256(raw).hexdigest(), source_commit="a" * 40, candidate_sha256=pin("candidate"))
    return checkpoint(raw, **(opts | overrides))


class ProductDelivery(unittest.TestCase):
    def test_review_only_positive_and_exact_cli(self):
        data = fixture()
        verified = review(data)
        self.assertEqual(verified["status"], "ready_for_human_review")
        self.assertEqual(verified["verified"]["role_count"], 15)
        self.assertFalse(verified["execution_authorized"])
        self.assertFalse(verified["release_authorized"])
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "proof.json")
            raw = encode(data)
            path.write_bytes(raw)
            args = [str(path), "--source-commit", "a" * 40, "--candidate-sha256", pin("candidate"),
                    "--report-sha256", sha256(raw).hexdigest()]
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main(args), 0)
            self.assertEqual(json.loads(output.getvalue()), verified)
            path.write_bytes(raw + b"\n")
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main(args), 1)
            self.assertIn("report_digest_mismatch", output.getvalue())

    def test_missing_qa_and_role_are_named(self):
        report = fixture()
        del report["isolated_qa"], report["release_review"], report["observed_roles"]["qa"]
        result = review(report)
        self.assertTrue({"docker_qa", "release_review", "role.qa"} <= set(result["missing"]))
        self.assertEqual(result["verified"], {})
        self.assertEqual(result["status"], "blocked")

    def test_independent_inputs_cannot_be_swapped(self):
        for override in ({"source_commit": "b" * 40}, {"candidate_sha256": pin("other")},
                         {"report_sha256": pin("stale")}, {"candidate_sha256": None}):
            with self.subTest(override=override):
                self.assertEqual(review(fixture(), **override)["status"], "blocked")

    def test_repinned_cross_candidate_wrong_role_and_bad_dependency_still_fail(self):
        for mutator in (lambda r: r["isolated_qa"].update(candidate_sha256=pin("other")),
                        lambda r: r["observed_roles"]["qa"].update(output_sha256=pin("other")),
                        lambda r: r["observed_roles"]["security"].update(skill="security.anything@5"),
                        lambda r: r["isolated_qa"].update(runtime="local_process"),
                        lambda r: r["isolated_qa"].update(exit_code=False),
                        lambda r: r["release_review"].update(release_authorized=True),
                        lambda r: r["release_review"]["steps"]["operations"].update(outcome="failed"),
                        lambda r: r["offline_worker_ticket"]["dependent_queue"].pop("followup"),
                        lambda r: r["offline_worker_ticket"]["dependent_queue"].update(followup={}),
                        lambda r: r["observed_roles"].update(qa={}),
                        lambda r: r["observed_roles"]["docs"].update(undocumented=True),
                        lambda r: r["offline_worker_ticket"]["dependent_queue"]["followup"].update(
                            receipt_sha256=r["offline_worker_ticket"]["dependent_queue"]["proof_sha256"]),
                        lambda r: r["offline_worker_ticket"]["dependent_queue"]["followup"].update(observed_roles=[])):
            report = fixture()
            mutator(report)
            self.assertEqual(review(report)["status"], "blocked")

    def test_bad_json_shape_never_produces_verified_fields(self):
        for raw in (b'{"version":1,"version":2}', b'{"n":1e1000}', b'[]', b'\xff'):
            result = checkpoint(raw, report_sha256=sha256(raw).hexdigest(), source_commit="a" * 40,
                                candidate_sha256=pin("candidate"))
            self.assertEqual(result["status"], "blocked")
        for key in ("isolated_qa", "release_review"):
            report = fixture()
            report[key] = {}
            self.assertEqual(review(report)["status"], "blocked")
