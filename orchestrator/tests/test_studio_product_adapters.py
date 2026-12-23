from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_build_brief import build_brief
from studio_builder_handoff import prepare_builder
from studio_maya_bridge import make_response
from studio_maya_inbox import (publish_pickup, read_queued_response, response_name, resume_name, QUEUE_DIRECTORY, save_resume)
from studio_product_adapters import LITERAL, OPERATOR, deliver_assignment, prepare_assignment
from studio_run_status import review_snapshot
from studio_work_order import REPOSITORY
from studio_work_order_ui import repository_order

FILE = "orchestrator/demo.py"
EDIT = {"path": FILE, "name": "ENABLED", "previous": False, "replacement": True}
PATCH = f"diff --git a/{FILE} b/{FILE}\n--- a/{FILE}\n+++ b/{FILE}\n@@ -1 +1 @@\n-ENABLED = False\n+ENABLED = True\n"


class ProductAdapters(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        self.repo = root / "repo"
        self.repo.mkdir()
        self.outbox = root / "outbox"
        self.outbox.mkdir(mode=0o700)

        def git(*args):
            return subprocess.check_output(["git", "-C", str(self.repo), *args], timeout=10)
        self.git = git
        git("init", "-q")
        git("remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
        (self.repo / "orchestrator").mkdir()
        for path in [FILE, "orchestrator/other.py"]:
            (self.repo / path).write_text("ENABLED = False\n")
        git("add", ".")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture")
        req = normalize("Enable sample", "Maintenance", "Change the fixture flag only.",
                        "Change ENABLED to True\nRequire human review")
        self.plan = plan = root / "jobs"
        packet = run_studio(plan, req, langgraph=True)
        handoff = build_brief(packet, review_snapshot(plan, packet["job_id"]))
        self.scope = (str(self.repo), (FILE,))
        order = repository_order(packet, handoff, self.scope)
        order_pin = order["work_order_sha256"]
        child = prepare_builder(self.repo, packet, order["work_order"], order_pin, [FILE])
        self.request = save_resume(self.outbox, packet, handoff, self.scope, order)["request"]
        self.pin = fingerprint(self.request)
        publish_pickup(self.outbox, self.repo, packet, order, child, order_pin, child["contract_sha256"], self.request)
        self.args = (self.outbox, self.repo, self.scope, self.pin)

    def test_operator_and_receipt_roundtrip_do_not_authorize_or_modify(self):
        assignment = prepare_assignment(*self.args, OPERATOR)
        response = make_response(self.request, PATCH)
        def send():
            return deliver_assignment(*self.args, assignment, fingerprint(assignment),
                                      response=response, response_pin=fingerprint(response))
        first = send()
        self.assertFalse(first["reused"])
        self.assertEqual(first["response_sha256"], fingerprint(response))
        self.assertEqual(first["assignment_sha256"], fingerprint(assignment))
        self.assertFalse(first["provider_called"] or first["staging_authorized"] or first["release_authorized"])
        self.assertEqual(read_queued_response(self.outbox, self.repo, self.request, first["response_sha256"]), response)
        self.assertEqual(send(), {**first, "reused": True})
        self.assertEqual(self.git("status", "--porcelain"), b"")

    def test_literal_edit_pins_intent_and_conflicting_route_cannot_replace_it(self):
        assignment = prepare_assignment(*self.args, LITERAL, edit=EDIT)
        with self.assertRaises(ValueError):
            deliver_assignment(*self.args, assignment, fingerprint(assignment),
                               edit={**EDIT, "name": "OTHER"})
        receipt = deliver_assignment(*self.args, assignment, fingerprint(assignment), edit=EDIT)
        self.assertEqual(receipt["response_sha256"], fingerprint(make_response(self.request, PATCH)))
        self.assertFalse(receipt["provider_called"])
        with patch("studio_product_adapters.LiteralBuilder.propose", side_effect=AssertionError("reran coding tool")):
            self.assertTrue(deliver_assignment(*self.args, assignment, fingerprint(assignment), edit=EDIT)["reused"])
        other = prepare_assignment(*self.args, OPERATOR)
        response = make_response(self.request, PATCH)
        with self.assertRaises(ValueError):
            deliver_assignment(*self.args, other, fingerprint(other), response=response, response_pin=fingerprint(response))
        self.assertEqual(self.git("status", "--porcelain"), b"")

    def test_unregistered_route_wrong_scope_unpinned_response_and_bad_patches(self):
        with self.assertRaises(ValueError):
            prepare_assignment(*self.args, "network@1")
        assignment = prepare_assignment(*self.args, OPERATOR)
        r = make_response(self.request, PATCH)
        for kw in ({"response": r, "response_pin": "0"*64},
                   {"response": {**r, "role": "grant"}, "response_pin": fingerprint({**r, "role":"grant"})}):
            with self.assertRaises(ValueError):
                deliver_assignment(*self.args, assignment, fingerprint(assignment), **kw)
        for bad in (PATCH.replace(FILE, "orchestrator/other.py"), PATCH.replace("-ENABLED = False", "-STALE = False")):
            resp = make_response(self.request, bad)
            with self.assertRaises(ValueError):
                deliver_assignment(*self.args, assignment, fingerprint(assignment),
                                   response=resp, response_pin=fingerprint(resp))
        with self.assertRaises(ValueError):
            prepare_assignment(self.outbox, self.repo, (str(self.repo), ("orchestrator/other.py",)), self.pin, OPERATOR)
        self.assertFalse(list(self.outbox.glob("response-*")))

    def test_expired_ticket_cannot_replay_and_crash_retry_is_exact(self):
        assignment = prepare_assignment(*self.args, OPERATOR)
        r = make_response(self.request, PATCH)
        def send():
            return deliver_assignment(*self.args, assignment, fingerprint(assignment), response=r, response_pin=fingerprint(r))
        with patch("studio_product_adapters.queue_response", side_effect=OSError("simulated interruption")):
            with self.assertRaises(OSError):
                send()
        self.assertFalse((self.outbox / response_name(self.pin, fingerprint(r))).exists())
        self.assertFalse(send()["reused"])
        with patch("studio_maya_inbox.time.time", return_value=self.request["context"]["authority"]["expires_at"]):
            with self.assertRaises(ValueError):
                send()


    def test_revoked_or_expired_ticket_cannot_deposit_either_route(self):
        routes = [(OPERATOR, {}, {"response": make_response(self.request, PATCH),
                                  "response_pin": fingerprint(make_response(self.request, PATCH))}),
                  (LITERAL, {"edit": EDIT}, {"edit": EDIT})]
        prepared = [(prepare_assignment(*self.args, r, **prepare), deliver) for r, prepare, deliver in routes]
        with patch("studio_maya_inbox.time.time", return_value=self.request["context"]["authority"]["expires_at"]):
            for assignment, kwargs in prepared:
                with self.subTest(case="expired", route=assignment["route"]), self.assertRaises(ValueError):
                    deliver_assignment(*self.args, assignment, fingerprint(assignment), **kwargs)
        (self.outbox / QUEUE_DIRECTORY / resume_name(self.pin)).unlink()
        for assignment, kwargs in prepared:
            with self.subTest(case="removed", route=assignment["route"]), self.assertRaises(ValueError):
                deliver_assignment(*self.args, assignment, fingerprint(assignment), **kwargs)
        self.assertEqual(self.git("status", "--porcelain"), b"")
        self.assertFalse(list(self.outbox.glob("response-*")) + list(self.outbox.glob("adapter-binding-*")))

    def test_dependency_requires_verified_qa_for_both_routes(self):
        req = normalize("Review second edit", "Maintenance", "Confirm only the tracked flag changes.",
                        "Require verified QA before delivery")
        packet = run_studio(self.plan, req, langgraph=True)
        handoff = build_brief(packet, review_snapshot(self.plan, packet["job_id"]))
        order = repository_order(packet, handoff, self.scope)
        order_pin = order["work_order_sha256"]
        child = prepare_builder(self.repo, packet, order["work_order"], order_pin, [FILE])
        request = save_resume(self.outbox, packet, handoff, self.scope, order, depends_on=self.pin)["request"]
        publish_pickup(self.outbox, self.repo, packet, order, child, order_pin, child["contract_sha256"], request)
        for route, kwargs in [(OPERATOR, {}), (LITERAL, {"edit": EDIT})]:
            with self.subTest(route=route), self.assertRaises(ValueError):
                prepare_assignment(self.outbox, self.repo, self.scope, fingerprint(request), route, **kwargs)
        self.assertEqual(self.git("status", "--porcelain"), b"")
        self.assertFalse(list(self.outbox.glob("response-*")) + list(self.outbox.glob("adapter-binding-*")))
