import copy
import unittest

from studio_github_gate import ACTIONS_APP_ID, REPO_ID, REQUIRED, EvidenceError, assess

HEAD, BASE, OTHER = "a" * 40, "b" * 40, "c" * 40


class GateTests(unittest.TestCase):
    def setUp(self):
        self.pr = {"number": 41, "state": "open", "draft": True, "merged": False,
                   "mergeable": True,
                   "head": {"repo": {"id": REPO_ID}, "sha": HEAD, "ref": "integration"},
                   "base": {"repo": {"id": REPO_ID}, "sha": BASE, "ref": "main"}}
        self.comparison = {"status": "ahead", "behind_by": 0}
        self.checks = [{"id": i + 1, "name": name, "head_sha": HEAD,
                        "app": {"id": ACTIONS_APP_ID}, "status": "completed",
                        "conclusion": "success"} for i, name in enumerate(REQUIRED)]
        self.total = None
        self.calls = []
        self.second_pr = None

    def read(self, path):
        self.calls.append(path)
        if path == "/pulls/41":
            return copy.deepcopy(self.second_pr if self.calls.count(path) > 1
                                 and self.second_pr is not None else self.pr)
        if path == f"/compare/{BASE}...{HEAD}?per_page=1":
            return self.comparison
        if path == f"/commits/{HEAD}/check-runs?filter=latest&per_page=100":
            return {"total_count": len(self.checks) if self.total is None else self.total,
                    "check_runs": self.checks}
        raise AssertionError(path)

    def state(self, expected, **overrides):
        result = assess(self.read, **{"number": 41, "expected_head": HEAD,
                        "expected_base": BASE, "target": "main", **overrides})
        self.assertEqual(result["state"], expected)
        self.assertFalse(result["release_authorized"])
        self.assertFalse(result["review_authorized"])
        self.assertFalse(result["write_authorized"])
        return result

    def test_exact_success_requests_review_only(self):
        receipt = self.state("HEAD_CHECKS_GREEN")
        self.assertEqual(receipt["next_action"], "request_independent_review")
        self.assertEqual(len(receipt["checks"]), 2)

    def test_wrong_head(self):
        self.pr["head"]["sha"] = OTHER
        self.state("REVISION_CHANGED")

    def test_wrong_base(self):
        self.pr["base"]["sha"] = OTHER
        self.state("REVISION_CHANGED")

    def test_wrong_repository(self):
        self.pr["head"]["repo"]["id"] = 99
        self.state("REVISION_CHANGED")

    def test_failing_check(self):
        self.checks[0]["conclusion"] = "failure"
        self.state("CI_NOT_GREEN")

    def test_skipped_is_not_green(self):
        self.checks[0]["conclusion"] = "skipped"
        self.state("CI_NOT_GREEN")

    def test_neutral_is_not_green(self):
        self.checks[0]["conclusion"] = "neutral"
        self.state("CI_NOT_GREEN")

    def test_pending_check(self):
        self.checks[0].update(status="in_progress", conclusion=None)
        self.state("CI_PENDING")

    def test_missing_check(self):
        self.checks.pop()
        self.state("CI_PENDING")

    def test_wrong_app(self):
        self.checks[0]["app"]["id"] = 99
        self.state("CI_PENDING")

    def test_stale_check(self):
        self.checks[0]["head_sha"] = OTHER
        self.state("CI_PENDING")

    def test_superseded_pr(self):
        self.second_pr = copy.deepcopy(self.pr)
        self.second_pr["head"]["sha"] = OTHER
        self.state("REVISION_CHANGED")

    def test_duplicate_running_check(self):
        self.checks.append({**self.checks[0], "id": 88, "status": "queued", "conclusion": None})
        self.state("CI_PENDING")

    def test_incomplete_inventory(self):
        self.total = 101
        self.state("EVIDENCE_UNKNOWN")

    def test_conflict(self):
        self.pr["mergeable"] = False
        self.state("CONFLICT")

    def test_base_not_ancestor(self):
        self.comparison.update(status="diverged", behind_by=1)
        self.state("BASE_DRIFT")

    def test_closed(self):
        self.pr["state"] = "closed"
        self.state("NOT_OPEN")

    def test_invalid_plan(self):
        self.state("INVALID_PLAN", expected_head="not-a-sha")
        self.assertEqual(self.calls, [])

    def test_transport_failure(self):
        def unavailable(path):
            raise EvidenceError("github_evidence_unavailable")
        result = assess(unavailable, number=41, expected_head=HEAD, expected_base=BASE, target="main")
        self.assertEqual(result["state"], "EVIDENCE_UNKNOWN")
        self.assertFalse(result["release_authorized"])


if __name__ == "__main__":
    unittest.main()
