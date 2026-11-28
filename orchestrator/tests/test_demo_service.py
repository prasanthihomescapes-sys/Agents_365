from contextlib import contextmanager
import copy
import time
import unittest
from unittest.mock import patch

from access_policy import AccessPolicy, Denied, Principal
from demo_service import DemoService, _EDITIONS
from resource_policy import Admission, Limits, ResourceBusy


def successful(edition, disabled, live):
    return {"results": {n: {"state": "blocked" if n in disabled else "review",
                           "result": None if n in disabled else {"items": [1]}, "error": None}
                        for n in _EDITIONS[edition]},
            "grades": {n: None if n in disabled else {"passed": True} for n in _EDITIONS[edition]}}


class DemoServiceTests(unittest.TestCase):
    def test_cache_keys_include_edition_and_controls_and_return_copies(self):
        service = DemoService()
        with patch("demo_service._execute", side_effect=successful) as execute:
            first = service.run("personal", [], session="a")
            first["results"]["life-management"]["result"]["items"].clear()
            second = service.run("personal", [], session="b")
            self.assertTrue(second["cached"])
            self.assertEqual(second["results"]["life-management"]["result"]["items"], [1])
            blocked = service.run("personal", ["life-management", "personal-finance"], session="a")
            self.assertEqual(blocked["results"]["life-management"]["state"], "blocked")
            self.assertTrue(service.run("personal", ["personal-finance", "life-management"], session="b")["cached"])
            self.assertFalse(service.run("enterprise", [], session="a")["cached"])
            self.assertEqual(execute.call_count, 3)

    def test_cache_hits_still_consume_rate_and_overload_never_executes(self):
        service = DemoService(admission=Admission(Limits(requests=2)))
        with patch("demo_service._execute", side_effect=successful) as execute:
            service.run("personal", [], session="a")
            self.assertTrue(service.run("personal", [], session="b")["cached"])
            with self.assertRaises(ResourceBusy):
                service.run("personal", [], session="new")
            self.assertEqual(execute.call_count, 1)

    def test_failed_results_are_retried_not_cached(self):
        service = DemoService()
        failed = successful("personal", [], False)
        failed["grades"]["life-management"]["passed"] = False
        with patch("demo_service._execute", side_effect=[failed, successful("personal", [], False)]) as execute:
            self.assertFalse(service.run("personal", [], session="a")["cached"])
            self.assertFalse(service.run("personal", [], session="a")["cached"])
            self.assertTrue(service.run("personal", [], session="a")["cached"])
            self.assertEqual(execute.call_count, 2)

    def test_guest_expired_identity_disabled_live_and_invalid_controls_denied(self):
        service = DemoService()
        user = Principal("alice", "alice@example.invalid", time.time() + 300)
        with patch("demo_service._execute") as execute, patch("demo_service.live_enabled", return_value=True):
            for principal in (None, Principal("alice", "a@example.invalid", 1)):
                with self.assertRaises(Denied):
                    service.run("executive", [], session="a", principal=principal, live=True)
            for edition, disabled in (("personal", []), ("executive", ["executive-operations"])):
                with self.assertRaises(Denied):
                    service.run(edition, disabled, session="a", principal=user, live=True)
            for edition, disabled in (("private", []), ("personal", ["executive-operations"]), ("personal", "x")):
                with self.assertRaises(ValueError):
                    service.run(edition, disabled, session="a")
            with patch("demo_service.live_enabled", return_value=False), self.assertRaises(Denied):
                service.run("executive", [], session="a", principal=user, live=True)
            execute.assert_not_called()

    def test_live_always_reauthorizes_and_bypasses_warm_cache(self):
        service = DemoService()
        user = Principal("alice", "alice@example.invalid", time.time() + 300)
        grants = []
        @contextmanager
        def approve(principal, session, rid):
            if rid != "approved":
                raise Denied("no approved grant")
            grants.append(rid)
            yield
        with patch("demo_service._execute", side_effect=successful) as execute, \
                patch("demo_service.live_enabled", return_value=True), \
                patch("demo_service.POLICY.activate", side_effect=approve):
            service.run("executive", [], session="a")
            for _ in range(2):
                self.assertFalse(service.run("executive", [], session="a", principal=user,
                                             live=True, request_id="approved")["cached"])
            with self.assertRaises(Denied):
                service.run("executive", [], session="a", principal=user, live=True, request_id="missing")
            self.assertTrue(service.run("executive", [], session="b")["cached"])
            self.assertEqual(grants, ["approved", "approved"])
            self.assertEqual([c.args[2] for c in execute.call_args_list], [False, True, True])

    def test_real_policy_replay_denied_and_overload_preserves_grant(self):
        policy = AccessPolicy()
        user = Principal("alice", "alice@example.invalid", time.time() + 300)
        admin = Principal("admin", "admin@example.invalid", time.time() + 300)
        service = DemoService(admission=Admission(Limits(concurrent=1)))
        with patch.dict("os.environ", {"AGENTS365_SUPER_ADMIN_EMAIL": admin.email,
                                       "AGENTS365_SUPER_ADMIN_SUB": admin.subject}):
            rid = policy.request(user, "a")
            policy.decide(admin, rid, True)
        with patch("demo_service.POLICY", policy), patch("demo_service.live_enabled", return_value=True), \
                patch("demo_service._execute", side_effect=successful) as execute:
            with service.admission.admit("busy"):
                with self.assertRaises(ResourceBusy):
                    service.run("executive", [], session="a", principal=user, live=True, request_id=rid)
            self.assertEqual(policy.status(user, "a", rid), "approved")
            service.run("executive", [], session="a", principal=user, live=True, request_id=rid)
            with self.assertRaises(Denied):
                service.run("executive", [], session="a", principal=user, live=True, request_id=rid)
            self.assertEqual(execute.call_count, 1)

    def test_actual_fixed_fixture_cache_and_disable_isolation_without_provider(self):
        service = DemoService()
        with patch("inference_broker.sdk_completion", side_effect=AssertionError("no provider allowed")):
            result = service.run("enterprise", [], session="a")
            self.assertEqual(len(result["results"]), 6)
            self.assertTrue(all(r["state"] == "review" for r in result["results"].values()))
            self.assertTrue(all(g["passed"] for g in result["grades"].values()))
            with patch("demo_service.Client", side_effect=AssertionError("cache must not open DB")):
                cached = service.run("enterprise", [], session="b")
                self.assertTrue(cached["cached"])
                self.assertEqual(result["results"], cached["results"])
            blocked = service.run("personal", ["life-management"], session="a")
            self.assertEqual(blocked["results"]["life-management"]["state"], "blocked")
            self.assertEqual(blocked["results"]["personal-finance"]["state"], "review")
            self.assertTrue(service.run("personal", ["life-management"], session="b")["cached"])

    def test_current_executive_version_can_be_disabled(self):
        service=DemoService()
        outcome=service.run("business",["executive-operations"],session="version-test")
        self.assertEqual(outcome["results"]["executive-operations"]["state"],"blocked")
        self.assertEqual(outcome["results"]["business-growth"]["state"],"review")

    def test_snapshot_ignores_later_mutation_of_fixture_dictionary(self):
        import demo_service
        original = copy.deepcopy(demo_service.CASES["personal-finance"][2])
        with patch.dict(demo_service.CASES["personal-finance"][2], {"budget_minor": 999}):
            service = DemoService()
            outcome = service.run("personal", [], session="a")
        self.assertEqual(outcome["results"]["personal-finance"]["result"]["remaining_minor"],
                         original["budget_minor"] - 120000)
