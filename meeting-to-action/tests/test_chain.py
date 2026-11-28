import json
import unittest
from unittest.mock import patch
from agent import SAMPLE, SAMPLE_ITEMS, SCHEMA, build_graph
from chain import build_chain, extract_items

class ChainTests(unittest.TestCase):
    def test_lcel_fixture(self):
        self.assertEqual(extract_items(SAMPLE,[],SCHEMA,"unused",fixture=SAMPLE_ITEMS),SAMPLE_ITEMS)
    def test_prompt_is_structured(self):
        seen=[]
        def transport(pv):
            seen.extend(pv.to_messages())
            return '{"items":[]}'
        self.assertEqual(build_chain(transport).invoke({"data":"fixture input"}),{"items":[]})
        self.assertEqual([m.type for m in seen],["system","human"])
        self.assertEqual(seen[1].content,"fixture input")
    def test_invalid_json_and_schema(self):
        for raw in ['{"items":[','{"items":{} }','{"items":[],"extra":true}','{"items":[NaN]}']:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    build_chain(lambda _:raw).invoke({"data":"fixture"})
    def test_duplicate_json_keys_and_extra_fields_denied(self):
        from chain import strict_json
        for raw in ['{"items":[],"items":[]}', '{"items":[{"kind":"action","kind":"decision","text":"x","owner":"","deadline":"","evidence":"x"}]}',
                    json.dumps({"items":[{**SAMPLE_ITEMS[0],"unexpected":True}]}),json.dumps({"items":[SAMPLE_ITEMS[0]]*101})]:
            with self.subTest(raw=raw[:100]),self.assertRaises(ValueError):strict_json(raw)
    def test_graph_retries_after_unverified_evidence(self):
        bad={**SAMPLE_ITEMS[1],"evidence":"not present"}
        replies=[json.dumps({"items":[bad]}),json.dumps({"items":SAMPLE_ITEMS})]
        with patch("chain.local_transport",side_effect=replies) as transport:
            out=build_graph().invoke({"transcript":SAMPLE,"demo":False})
        self.assertEqual(out["attempts"],2)
        self.assertEqual(out["accepted"],SAMPLE_ITEMS)
        self.assertEqual(transport.call_count,2)
        self.assertIn("missing exact source evidence",transport.call_args_list[1].args[0].to_messages()[1].content)
    def test_graph_stops_after_two_invalid_responses(self):
        with patch("chain.local_transport",return_value='{"items":[') as transport:
            out=build_graph().invoke({"transcript":SAMPLE,"demo":False})
        self.assertEqual(out["attempts"],2)
        self.assertEqual(out["accepted"],[])
        self.assertTrue(out["issues"])
        self.assertEqual(transport.call_count,2)
