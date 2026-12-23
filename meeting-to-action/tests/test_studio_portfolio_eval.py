import contextlib
import io
import os
import unittest
from unittest.mock import patch

import studio_portfolio_eval as studio


class StudioPortfolioEvalTests(unittest.TestCase):
    def run_without_network(self):
        with patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true",
                                     "LANGSMITH_API_KEY": "fixture-not-a-secret",
                                     "LANGSMITH_ENDPOINT": "https://example.invalid"}):
            with patch("socket.socket.connect", side_effect=AssertionError("unexpected connection")) as connect:
                with patch("socket.getaddrinfo", side_effect=AssertionError("unexpected DNS")) as dns:
                    with contextlib.redirect_stdout(io.StringIO()):
                        report = studio.local_evaluation()
            connect.assert_not_called()
            dns.assert_not_called()
        return report

    def test_actual_studio_runs_are_scored_and_remain_offline(self):
        report = self.run_without_network()
        self.assertTrue(report["passed"])
        self.assertFalse(report["release_authorized"])
        self.assertEqual(set(report["cases"]), set(studio.CASES))
        for case in report["cases"].values():
            self.assertEqual(case["checks"], dict.fromkeys(studio.METRICS, True))
            self.assertTrue(case["run_succeeded"])
        self.assertNotIn("Fictional export", repr(report))

    def test_incorrect_route_reference_fails_even_when_graph_returns(self):
        alternate = {key: value.copy() for key, value in studio.CASES.items()}
        alternate["worker_does_not_advance"]["submitted"] = studio.ROSTER
        with patch.object(studio, "CASES", alternate):
            report = self.run_without_network()
        self.assertFalse(report["passed"])
        self.assertTrue(report["cases"]["worker_does_not_advance"]["run_succeeded"])
        self.assertFalse(report["cases"]["worker_does_not_advance"]["checks"]["exact_route"])

    def test_missing_evaluation_rows_raise_instead_of_passing(self):
        with patch("portfolio_eval.evaluate", return_value=[]):
            with self.assertRaisesRegex(ValueError, "Required fixture result missing"):
                studio.local_evaluation()
