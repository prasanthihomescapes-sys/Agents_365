from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_builder_dispatch import dispatch
from studio_builder_handoff import bounded_git, prepare_builder
from studio_model_replay import ReplayBlocked, ReplayBuilder, Route, decode_patch, request_bytes, wire_hash
from studio_work_order import draft

TARGET = "orchestrator/adapter_probe.py"
DIFF = (f"diff --git a/{TARGET} b/{TARGET}\nnew file mode 100644\n--- /dev/null\n+++ b/{TARGET}\n"
        '@@ -0,0 +1,2 @@\n+def remaining(checks):\n+    return sum(check != "passed" for check in checks)\n')


def response(route):
    payload = {"model": route.model, "choices": [{
        "finish_reason": "stop", "message": {"role": "assistant",
                                                 "content": json.dumps({"unified_diff": DIFF})},
    }]}
    if route.gateway == "openrouter":
        payload["provider"] = route.provider_label
    return payload


class ModelReplayTests(unittest.TestCase):
    def test_both_wire_formats_reach_real_scoped_staging_no_network(self):
        with TemporaryDirectory() as storage:
            home = Path(storage)
            repo = home / "repo"
            repo.mkdir()
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
            bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "--allow-empty", "-qm", "base")
            for route in (Route("openai_direct", "synthetic-test", 256),
                          Route("openrouter", "synthetic/test", 256, "example", "Example")):
                with self.subTest(gateway=route.gateway):
                    brief = normalize("Replay " + route.gateway, "New feature", "Draft a test helper.",
                                      "Return one scoped diff.")
                    packet = run_studio(home / "ledger", brief)
                    approved = draft(repo, packet, fingerprint(packet), [TARGET], ttl=1800)
                    order, pin = approved["work_order"], approved["work_order_sha256"]
                    child = prepare_builder(repo, packet, order, pin, [TARGET])
                    contract, child_pin = child["contract"], child["contract_sha256"]
                    request = request_bytes(route, contract["context"])
                    shell = json.loads(request)
                    self.assertEqual(shell["max_completion_tokens"], 256)
                    self.assertFalse(shell["stream"])
                    self.assertNotIn("tools", shell)
                    self.assertNotIn(str(repo), request.decode())
                    self.assertNotIn(child_pin, request.decode())
                    self.assertNotIn(pin, request.decode())
                    if route.gateway == "openrouter":
                        self.assertEqual(shell["provider"]["only"], ["example"])
                        self.assertFalse(shell["provider"]["allow_fallbacks"])
                        self.assertTrue(shell["provider"]["require_parameters"])
                    else:
                        self.assertFalse(shell["store"])
                    adapter = ReplayBuilder(route, wire_hash(request), json.dumps(response(route)).encode())
                    with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")) as connect:
                        first = dispatch(repo, home / "jobs", packet, order, pin, contract, child_pin, adapter)
                        repeat = dispatch(repo, home / "jobs", packet, order, pin, contract, child_pin, adapter)
                    connect.assert_not_called()
                    self.assertFalse(first["adapter_output_reused"])
                    self.assertTrue(repeat["adapter_output_reused"])
                    self.assertEqual(first["receipt_sha256"], repeat["receipt_sha256"])
                    self.assertFalse(repeat["release_authorized"])
                    self.assertEqual(first["receipt"]["paths"], [TARGET])
                    self.assertIn(b"def remaining(checks)", bounded_git(first["candidate_path"], "show", f":{TARGET}"))
            self.assertEqual(bounded_git(repo, "status", "--porcelain"), b"")

    def test_route_response_and_tool_boundaries_block_bad_output(self):
        route = Route("openrouter", "synthetic/test", 256, "example", "Example")
        valid = response(route)
        for changes, reason in (
            ({"model": "unapproved"}, "unexpected_model_or_error"),
            ({"provider": "Other"}, "unexpected_upstream_provider"),
            ({"choices": []}, "single_completion_required"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ReplayBlocked, reason):
                decode_patch(route, json.dumps({**valid, **changes}).encode())
        for key, value, reason in (
            ("finish_reason", "length", "incomplete_response"),
            ("tool_calls", [{"id": "not-permitted"}], "non_patch_output"),
            ("refusal", "declined", "non_patch_output"),
            ("content", '{"unified_diff":"x","unified_diff":"y"}', "malformed_response"),
            ("content", '{"unified_diff":"x","approval":"yes"}', "patch_schema_mismatch"),
        ):
            different = deepcopy(valid)
            choice = different["choices"][0]
            (choice if key == "finish_reason" else choice["message"])[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ReplayBlocked, reason):
                decode_patch(route, json.dumps(different).encode())

    def test_replay_cannot_accept_a_different_serialized_request(self):
        route = Route("openai_direct", "synthetic-test", 256)
        adapter = ReplayBuilder(route, "0" * 64, json.dumps(response(route)).encode())
        context = {"authority": {"effect": "produce_patch_draft_only", "allowed_artifact": "unified_diff",
                                 "tool_execution_authorized": False, "release_authorized": False,
                                 "allow_paths": [TARGET]},
                   "task": {"goal": "Do not send", "acceptance_criteria": ["One diff"], "constraints": ""},
                   "evidence": {"base_source_refs": []}}
        self.assertIsNone(adapter.propose({"context": context}))
