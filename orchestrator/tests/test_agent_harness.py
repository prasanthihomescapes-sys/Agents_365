from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import unittest
from unittest.mock import Mock

from agent_harness import a2a, okf
from agent_harness.demo import smoke
from agent_harness.policy import Blocked, LocalGrant
from agent_harness.runtime import MetadataInspector, handle


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.knowledge = okf.concept("Reference", "Test", "# Fixture\nPlain text only.\n")
        self.pin = sha256(self.knowledge).hexdigest()
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.grant = LocalGrant("agent-a", "tenant-a", "task-a", "inspect-knowledge", self.pin,
                                self.now + timedelta(seconds=60))
        self.wire = a2a.request("message-a", "task-a", "inspect-knowledge", self.pin)
        self.adapter = MetadataInspector()

    def route(self, **changes):
        return handle(**({"wire": self.wire, "version": "1.0", "principal": "agent-a", "tenant": "tenant-a",
                         "grant": self.grant, "knowledge": self.knowledge, "adapter": self.adapter,
                         "now": self.now} | changes))

    def test_roundtrip_and_provider_swap_share_contract(self):
        second = Mock(adapter_id="other-offline-v1")
        second.inspect.return_value = {"kind": "Reference", "title": "Test", "lineCount": 2}

        def receipt(raw):
            reply = json.loads(raw)["message"]
            self.assertEqual(reply["role"], "ROLE_AGENT")
            return reply["parts"][0]["data"]

        first = receipt(self.route())
        other = receipt(self.route(adapter=second))
        self.assertEqual(first["outputSha256"], other["outputSha256"])
        self.assertNotEqual(first["adapter"], other["adapter"])
        self.assertEqual(first["authority"], "none")
        self.assertEqual(first["knowledgeSha256"], self.pin)
        self.assertEqual(self.route(), self.route())

    def test_missing_cross_tenant_expired_and_wrong_pin_stop_before_adapter(self):
        adapter = Mock(adapter_id="never-called")
        for change in [{"grant": None}, {"tenant": "tenant-b"}, {"principal": "agent-b"},
                       {"now": self.grant.expires_at}, {"version": "0.3"},
                       {"wire": a2a.request("message-a", "task-b", "inspect-knowledge", self.pin)},
                       {"knowledge": self.knowledge + b"changed"},
                       {"grant": replace(self.grant, expires_at=self.now + timedelta(hours=1))}]:
            with self.subTest(change=change), self.assertRaises(Blocked):
                self.route(adapter=adapter, **change)
        adapter.inspect.assert_not_called()

    def test_unknown_authority_fields_and_wrong_adapter_output_fail(self):
        raw = json.loads(self.wire)
        raw["message"]["parts"][0]["data"]["authority"] = "granted"
        bad = Mock(adapter_id="bad")
        bad.inspect.return_value = {"kind": "Reference", "title": "Test", "lineCount": 2, "authority": "granted"}
        with self.assertRaises(Blocked):
            self.route(wire=a2a.canonical(raw), adapter=bad)
        bad.inspect.assert_not_called()
        with self.assertRaises(Blocked):
            self.route(adapter=bad)

    def test_duplicate_key_and_unsupported_okf_fail(self):
        with self.assertRaises(Blocked):
            self.route(wire=b'{"message":{},"message":{}}')
        raw = b"---\ntype: Reference\ntitle: Unsafe profile\n---\nBody"
        pin = sha256(raw).hexdigest()
        with self.assertRaises(Blocked):
            self.route(knowledge=raw, grant=replace(self.grant, knowledge_sha256=pin),
                       wire=a2a.request("message-a", "task-a", "inspect-knowledge", pin))

    def test_existing_langgraph_gate_drives_offline_handoff(self):
        result = smoke()
        self.assertEqual(result["verified_planning_roles"], 15)
        self.assertFalse(result["live_provider"])
        self.assertEqual(result["a2a"]["message"]["parts"][0]["data"]["authority"], "none")
