import os
import json
import unittest
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from inference_broker import broker,BrokerUnavailable,config
from evals.meeting import GOLDEN_TRANSCRIPT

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
        with patch("inference_broker.config",return_value=("https://example.invalid","fixture","not-a-real-key")),patch("inference_broker.reserve"),patch("inference_broker.provider_request",return_value='{"items":[]}') as provider:
            with broker(self.payload(),"executive-operations") as env:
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
    def test_free_provider_fixed(self):
        with patch.dict(os.environ,{"AGENTS365_LIVE_ENABLED":"1","AGENTS365_QUOTA_CONFIRMED":"1","AGENTS365_INFERENCE_KEY":"fixture-key","AGENTS365_INFERENCE_MODEL":"ignored"},clear=True):
            self.assertEqual(config()[:2],("https://openrouter.ai/api/v1/chat/completions","openrouter/free"))
