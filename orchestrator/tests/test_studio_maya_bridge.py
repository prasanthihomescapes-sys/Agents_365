import unittest

from core import fingerprint
from studio_maya_bridge import MayaBuilder, REQUEST_VERSION, make_response


class MayaBridgeTests(unittest.TestCase):
    def test_response_is_bound_to_exact_request_and_requires_an_independent_pin(self):
        request = {"version": REQUEST_VERSION, "recipient": "maya", "context": {"work": "a"}}
        raw = "diff --git a/studio_app.py b/studio_app.py\n"
        response = make_response(request, raw)
        pin = fingerprint(response)
        with self.assertRaisesRegex(ValueError, "approved pin"):
            MayaBuilder(request, response, "0" * 64)
        with self.assertRaisesRegex(ValueError, "current request"):
            MayaBuilder({**request, "context": {"work": "b"}}, response, pin)
        with self.assertRaisesRegex(ValueError, "current request"):
            altered = {**response, "patch": raw + "# unexpected\n"}
            MayaBuilder(request, altered, fingerprint(altered))
        builder = MayaBuilder(request, response, pin)
        with self.assertRaisesRegex(ValueError, "scope changed"):
            builder.propose({"context": {"work": "b"}})
        self.assertEqual(builder.propose({"context": request["context"]}), raw.encode())
