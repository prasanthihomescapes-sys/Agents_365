import os
import json
import unittest
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from inference_broker import broker,BrokerUnavailable,config,provider_request,sdk_completion,ProviderReply
from evals.meeting import GOLDEN_TRANSCRIPT
from access_policy import POLICY,Principal
from financial_policy import Ledger
from security_audit import AuditStore
import tempfile
from pathlib import Path
from contextlib import contextmanager
import time

@contextmanager
def approved():
    user=Principal("fictional-user","user@example.invalid",time.time()+600)
    admin=Principal("fictional-admin","admin@example.invalid",time.time()+600)
    with tempfile.TemporaryDirectory() as root:
        ledger=Ledger.initialize(Path(root)/"budget.db",route="scoped-proxy",daily_calls=8,lifetime_calls=8,per_call_microusd=1,daily_microusd=8,lifetime_microusd=8)
        ledger.install_security_audit()
        ledger.set_enabled(True)
        with patch.dict(os.environ,{"AGENTS365_SUPER_ADMIN_EMAIL":admin.email,"AGENTS365_SUPER_ADMIN_SUB":admin.subject}),patch("inference_broker.budget_for",return_value=ledger),patch.object(POLICY,"audit_factory",lambda:AuditStore(ledger)):
            rid=POLICY.request(user,"test-session")
            POLICY.decide(admin,rid,True)
            with POLICY.activate(user,"test-session",rid):yield ledger

class BrokerTests(unittest.TestCase):
    def payload(self):return {"demo":True,"live":True,"transcript":GOLDEN_TRANSCRIPT}
    def test_disabled_default_and_private_denied(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertIsNone(config())
            with self.assertRaises(BrokerUnavailable):
                with broker(self.payload(),"executive-operations"):pass
        with self.assertRaises(BrokerUnavailable):
            with broker({**self.payload(),"transcript":"private"},"executive-operations"):pass
        with self.assertRaises(BrokerUnavailable):
            with broker(self.payload(),"other"):pass
    def test_token_and_two_call_cap(self):
        with patch("inference_broker.config",return_value=("https://example.invalid","fixture","not-a-real-key")),patch("inference_broker.provider_request",return_value=ProviderReply('{"items":[]}')) as provider:
            with approved() as ledger, broker(self.payload(),"executive-operations") as env:
                self.assertEqual(set(env),{"AGENTS365_BROKER_PORT","AGENTS365_BROKER_TOKEN"})
                url="http://127.0.0.1:"+env["AGENTS365_BROKER_PORT"]+"/infer"
                def call(token,body=b""):
                    return json.loads(urlopen(Request(url,data=body,headers={"Authorization":"Bearer "+token}),timeout=3).read())
                for token,body in [("bad",b""),(env["AGENTS365_BROKER_TOKEN"],b"private")]:
                    with self.assertRaises(HTTPError) as exc:call(token,body)
                    self.assertEqual(exc.exception.code,403)
                for _ in range(2):self.assertEqual(call(env["AGENTS365_BROKER_TOKEN"]),{"content":'{"items":[]}'})
                with self.assertRaises(HTTPError) as exc:call(env["AGENTS365_BROKER_TOKEN"])
                self.assertEqual(exc.exception.code,429)
                self.assertEqual(provider.call_count,2)
                self.assertEqual(ledger.summary()["calls_reserved"],2)
    def test_free_provider_fixed(self):
        with patch.dict(os.environ,{"AGENTS365_LIVE_ENABLED":"1","AGENTS365_QUOTA_CONFIRMED":"1","AGENTS365_INFERENCE_KEY":"fixture-key","AGENTS365_INFERENCE_MODEL":"ignored"},clear=True):
            self.assertEqual(config()[:2],("https://openrouter.ai/api/v1","openrouter/openrouter/free"))

    def test_managed_live_lcel_and_langgraph_with_mock_provider(self):
        import tempfile
        from signal_bus import Client
        from evals.meeting import GOLDEN_ITEMS,FIELDS
        reply=json.dumps({"items":[dict(zip(FIELDS,row)) for row in GOLDEN_ITEMS]})
        with tempfile.TemporaryDirectory() as root, patch("inference_broker.config",return_value=("https://example.invalid","fixture","not-a-real-key")),patch("inference_broker.provider_request",return_value=ProviderReply(reply)) as provider:
            c=Client(root,"broker-test","enterprise")
            try:
                payload={**self.payload(),"as_of":"2026-11-28"}
                t=c.publish("business","fixture","live-1","executive.meeting",payload)
                o=c.domains["business"]
                with approved():o.run_one()
                row=o.get(t)
                self.assertEqual(row["status"],"review",row["error"])
                self.assertTrue(json.loads(row["evaluation"])["passed"])
                self.assertEqual(provider.call_count,1)
            finally:c.close()

    def test_sdk_transport_fixed_prompt_and_no_retries(self):
        from types import SimpleNamespace
        result=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"items":[]}'))])
        with patch("inference_broker.sdk_completion",return_value=result) as complete:
            self.assertEqual(provider_request(("https://openrouter.ai/api/v1","openrouter/openrouter/free","fixture-key")).content,'{"items":[]}')
            kw=complete.call_args.kwargs
            self.assertEqual(kw["model"],"openrouter/openrouter/free")
            self.assertEqual(kw["api_base"],"https://openrouter.ai/api/v1")
            self.assertEqual(kw["messages"][1]["content"],GOLDEN_TRANSCRIPT)
            self.assertEqual(kw["num_retries"],0)
            self.assertEqual(kw["max_retries"],0)
            self.assertEqual(kw["timeout"],15)
            self.assertEqual(kw["max_tokens"],1200)
            self.assertFalse(kw["stream"])
            self.assertNotIn("fallbacks",kw)
            self.assertNotIn("tools",kw)
    def test_proxy_requires_https_and_scoped_alias(self):
        settings={"AGENTS365_LIVE_ENABLED":"1","AGENTS365_QUOTA_CONFIRMED":"1","AGENTS365_INFERENCE_KEY":"fixture-key","AGENTS365_INFERENCE_PROVIDER":"litellm","AGENTS365_INFERENCE_BASE":"https://proxy.example.invalid/v1","AGENTS365_INFERENCE_MODEL":"demo-free"}
        with patch.dict(os.environ,settings,clear=True):
            self.assertEqual(config()[:2],("https://proxy.example.invalid/v1","openai/demo-free"))
            for invalid in ("http://proxy.example.invalid","https://u:p@proxy.example.invalid","https://proxy.example.invalid?key=x"):
                os.environ["AGENTS365_INFERENCE_BASE"]=invalid
                self.assertIsNone(config())
            os.environ["AGENTS365_INFERENCE_BASE"]=settings["AGENTS365_INFERENCE_BASE"]
            os.environ["AGENTS365_INFERENCE_MODEL"]="openrouter/paid"
            self.assertIsNone(config())
    def test_sdk_import_and_invocation(self):
        # SDK installed and imported in CI; no provider network call.
        with patch.dict(os.environ,{"LITELLM_LOCAL_MODEL_COST_MAP":"True","LITELLM_LOCAL_AUTOROUTER_PRESETS":"True","LITELLM_TELEMETRY":"False"}):
            import litellm
            from importlib.metadata import version
            self.assertEqual(version("litellm"),"1.111.0")
            with patch.object(litellm,"completion",return_value="sentinel") as complete:
                self.assertEqual(sdk_completion(model="openrouter/openrouter/free",num_retries=0),"sentinel")
                self.assertFalse(litellm.telemetry)
                complete.assert_called_once_with(model="openrouter/openrouter/free",num_retries=0)

    def test_payload_live_flag_without_approval_denied(self):
        with tempfile.TemporaryDirectory() as root:
            ledger=Ledger.initialize(Path(root)/"budget.db",route="scoped-proxy",daily_calls=8,lifetime_calls=8,per_call_microusd=1,daily_microusd=8,lifetime_microusd=8)
            ledger.set_enabled(True)
            with patch("inference_broker.config",return_value=("https://example.invalid","fixture","not-a-real-key")),patch("inference_broker.budget_for",return_value=ledger),patch("inference_broker.provider_request") as provider:
                with self.assertRaises(BrokerUnavailable):
                    with broker(self.payload(),"executive-operations"):pass
                provider.assert_not_called()
                self.assertEqual(ledger.summary()["calls_reserved"],0)

    def test_missing_ledger_denies_even_with_provider_flags(self):
        with patch("inference_broker.config",return_value=("https://example.invalid","fixture","not-a-real-key")),patch.dict(os.environ,{},clear=True),patch("inference_broker.provider_request") as provider:
            with self.assertRaises(BrokerUnavailable):
                with broker(self.payload(),"executive-operations"):pass
            provider.assert_not_called()

    def test_changed_admin_pin_denies_prior_grant(self):
        with patch("inference_broker.config",return_value=("https://example.invalid","fixture","not-a-real-key")),patch("inference_broker.provider_request") as provider:
            with approved() as ledger, patch.dict(os.environ,{"AGENTS365_SUPER_ADMIN_SUB":"different-admin"}):
                with self.assertRaises(BrokerUnavailable):
                    with broker(self.payload(),"executive-operations"):pass
                provider.assert_not_called()
                self.assertEqual(ledger.summary()["calls_reserved"],0)
