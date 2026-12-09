"""Negative evidence cases for the join; CI exercises real Docker on one brief."""
from copy import deepcopy
import unittest

from core import fingerprint
from engineering_roles import ROLES
from studio_maya_bridge import REQUEST_VERSION, SKILL as STAGE_SKILL, make_response
from studio_product_adapters import LITERAL
from studio_product_delivery import SKILLS
from studio_product_lineage import verify_lineage
from studio_team_qa import QA_SKILL


def fixture():
    pin = "a" * 64
    intake = {"requirements_sha256": pin, "review_packet_sha256": "b" * 64, "job_id": "c" * 64,
              "status": "ready_for_build_review", "execution_authorized": False, "release_authorized": False,
              "roles": [{"role": r, "assigned_skill_executed": False} for r in ROLES]}
    intake["receipt_sha256"] = fingerprint(intake)
    plan = {"base_commit": "d" * 40, "packet_sha256": intake["review_packet_sha256"],
            "job_id": intake["job_id"], "allow_paths": ["studio_app.py"]}
    order = {"work_order": plan, "work_order_sha256": fingerprint(plan), "release_authorized": False}
    request = {"version": REQUEST_VERSION, "recipient": "maya", "contract_sha256": "e" * 64,
               "context": {"task": {"job_id": plan["job_id"]},
                           "authority": {"allow_paths": plan["allow_paths"], "base_commit": plan["base_commit"],
                                         "effect": "produce_patch_draft_only"}},
               "release_authorized": False}
    response = make_response(request, "diff --git a/studio_app.py b/studio_app.py\n")
    assignment = {"request_sha256": fingerprint(request), "contract_sha256": request["contract_sha256"],
                  "work_order_sha256": order["work_order_sha256"], "ticket_sha256": "f" * 64,
                  "scope_sha256": "1" * 64, "route": LITERAL, "release_authorized": False}
    proposal = {**assignment, "status": "queued_unapproved", "assignment_sha256": fingerprint(assignment),
                "response_sha256": fingerprint(response), "patch_sha256": response["patch_sha256"],
                "staging_authorized": False, "provider_called": False}
    body = {"context_sha256": fingerprint(request["context"]), "contract_sha256": request["contract_sha256"], "patch_sha256": response["patch_sha256"],
            "candidate_sha256": "2" * 64, "paths": plan["allow_paths"], "base_commit": plan["base_commit"],
            "release_authorized": False}
    record = {"work_order": plan, "receipt": body, "receipt_sha256": fingerprint(body), "work_order_sha256": order["work_order_sha256"]}
    qa = {"candidate_sha256": body["candidate_sha256"], "builder_receipt_sha256": record["receipt_sha256"],
          "profile": "studio-unit", "runtime": "local_docker_only", "qa_skill": QA_SKILL,
          "snapshot_sha256": "3" * 64, "capsule_sha256": "4" * 64, "output_sha256": "5" * 64,
          "status": "verification_passed", "test_suite_passed": True, "exit_code": 0, "release_authorized": False}
    steps = {"operations": {"skill": SKILLS["operations"], "outcome": "reconciled"},
             "release": {"skill": SKILLS["release"], "outcome": "ready_for_human_review"}}
    review = {"status": "ready_for_human_review", "builder_receipt_sha256": record["receipt_sha256"],
              "steps": steps, "release_authorized": False}
    queue_proof = {k: qa[k] for k in ("candidate_sha256", "builder_receipt_sha256", "capsule_sha256",
                                     "snapshot_sha256", "output_sha256")}
    queue_proof.update(ticket_sha256=assignment["ticket_sha256"], status=review["status"], release_authorized=False)
    observed = {k: {"skill": v, "output_sha256": "6" * 64} for k, v in SKILLS.items()}
    observed["build"] = {"skill": STAGE_SKILL, "output_sha256": record["receipt_sha256"]}
    observed["qa"]["output_sha256"] = fingerprint(qa)
    for role, row in steps.items():
        observed[role]["output_sha256"] = fingerprint(row)
    return dict(requirements_pin=pin, intake=intake, order=order, request=request, assignment=assignment,
                proposal=proposal, response=response, record=record, observed=observed, qa=qa,
                review=review, queue_proof=queue_proof)


class LineageTests(unittest.TestCase):
    def test_join_is_review_only_and_declares_absent_qa(self):
        args = fixture()
        result = verify_lineage(**args)
        self.assertEqual(result["status"], "ready_for_human_review")
        self.assertEqual(result["verified"]["role_count"], 15)
        self.assertFalse(result["execution_authorized"] or result["release_authorized"])
        result = verify_lineage(**(args | dict(qa=None, review=None, queue_proof=None)))
        self.assertEqual(result["status"], "blocked")
        self.assertIn("docker_qa", result["missing"])
        self.assertEqual(result["verified"], {})

    def test_rehashed_qa_from_another_candidate_cannot_pass(self):
        args = fixture()
        args["qa"]["candidate_sha256"] = "7" * 64
        args["observed"]["qa"]["output_sha256"] = fingerprint(args["qa"])
        args["queue_proof"]["candidate_sha256"] = args["qa"]["candidate_sha256"]
        result = verify_lineage(**args)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("qa_does_not_match_candidate", result["errors"])

    def test_cross_brief_proposal_or_queue_receipt_blocks(self):
        for stage, key in (("intake", "job_id"), ("proposal", "request_sha256"),
                           ("queue_proof", "ticket_sha256"), ("review", "builder_receipt_sha256")):
            args = deepcopy(fixture())
            args[stage][key] = "8" * 64
            if stage == "intake":
                old = args[stage].pop("receipt_sha256")
                args[stage]["receipt_sha256"] = fingerprint(args[stage])
                self.assertNotEqual(old, args[stage]["receipt_sha256"])
            with self.subTest(stage=stage):
                self.assertEqual(verify_lineage(**args)["status"], "blocked")
