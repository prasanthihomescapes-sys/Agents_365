import contextlib
import io
import os
import unittest
from unittest.mock import patch

from portfolio_eval import METRICS, SAMPLE, local_evaluation, references


class PortfolioEvalTests(unittest.TestCase):
    def evaluate_without_network(self):
        # If SDK callbacks attempt a request, the test fails even if the SDK
        # catches that exception internally. No real keys are read or needed.
        with patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true",
                                     "LANGSMITH_API_KEY": "fixture-not-a-secret",
                                     "LANGSMITH_ENDPOINT": "https://example.invalid"}):
            with patch("socket.socket.connect", side_effect=AssertionError("unexpected network")) as connect:
                with patch("socket.getaddrinfo", side_effect=AssertionError("unexpected DNS")) as dns:
                    with contextlib.redirect_stdout(io.StringIO()):
                        report = local_evaluation()
                connect.assert_not_called()
                dns.assert_not_called()
        return report

    def test_real_sdk_runs_fixed_graph_cases_with_no_upload_and_no_raw_data(self):
        report = self.evaluate_without_network()
        self.assertTrue(report["passed"])
        self.assertFalse(report["release_authorized"])
        self.assertEqual(set(report["cases"]), set(references()))
        self.assertEqual(len({x["trace_id"] for x in report["cases"].values()}), 4)
        for row in report["cases"].values():
            self.assertEqual(row["checks"], dict.fromkeys(METRICS, True))
        self.assertNotIn(SAMPLE.splitlines()[0], repr(report))

    def test_wrong_reference_detects_regression_even_if_graph_runs(self):
        expectations = references()
        expectations["fixture_baseline"]["items"] = []
        with patch("portfolio_eval.references", return_value=expectations):
            report = self.evaluate_without_network()
        self.assertFalse(report["passed"])
        self.assertTrue(report["cases"]["fixture_baseline"]["run_succeeded"])
        self.assertFalse(report["cases"]["fixture_baseline"]["checks"]["exact_items"])
