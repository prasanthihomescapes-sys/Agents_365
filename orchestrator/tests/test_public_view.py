import json
import unittest
from public_view import public_outcome
from evals.golden_domains import CASES
from evals.meeting import FIELDS,GOLDEN_ITEMS

class PublicViewTests(unittest.TestCase):
    def test_no_raw_backend_diagnostics_or_unknown_fields(self):
        private="BACKEND_SECRET_SENTINEL"
        result={**CASES["personal-finance"][3],"database_dsn":private}
        data={"results":{"personal-finance":{"state":"review","result":result,"error":private},
                         "unknown":{"state":"review","result":private}},
              "grades":{"personal-finance":{"passed":True,"rubric":private}},"credential":private}
        out=public_outcome(data)
        self.assertEqual(out["personal-finance"]["state"],"review")
        self.assertNotIn(private,json.dumps(out))
        self.assertNotIn("unknown",out)
    def test_unverified_and_malformed_outputs_fail_closed(self):
        for result in ({"expense_total_minor":"secret","remaining_minor":1},None):
            data={"results":{"personal-finance":{"state":"review","result":result}},
                  "grades":{"personal-finance":{"passed":True}}}
            self.assertEqual(public_outcome(data)["personal-finance"]["state"],"unavailable")
        data={"results":{"personal-finance":{"state":"review","result":CASES["personal-finance"][3]}},
              "grades":{"personal-finance":{"passed":False}}}
        self.assertEqual(public_outcome(data)["personal-finance"]["state"],"unavailable")
    def test_provider_draft_text_not_serialized(self):
        items=[dict(zip(FIELDS,row)) for row in GOLDEN_ITEMS]
        result={"meeting":{"accepted":items,"minutes":"SECRET_SENTINEL","email":"SECRET_SENTINEL"}}
        data={"results":{"executive-operations":{"state":"review","result":result}},
              "grades":{"executive-operations":{"passed":True}}}
        out=public_outcome(data)
        self.assertEqual(out["executive-operations"]["state"],"review")
        self.assertEqual(len(out["executive-operations"]["drafts"]),5)
        self.assertNotIn("SECRET_SENTINEL",json.dumps(out))
        items[0]["text"]="SECRET_SENTINEL"
        self.assertEqual(public_outcome(data)["executive-operations"]["state"],"unavailable")
