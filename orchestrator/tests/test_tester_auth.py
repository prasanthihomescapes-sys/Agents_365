from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from access_policy import AccessPolicy, Denied, authenticated, administrator
from demo_service import DemoService
from resource_policy import Admission, Limits, ResourceBusy
from tester_auth import TesterAuth, TesterDenied, accounts, code_hash

# Fictional test credentials only; actual access codes are generated outside Git.
CODE = "a" * 43
RAW = json.dumps({"tester01": code_hash("tester01", CODE),
                  "tester02": code_hash("tester02", "b" * 43)})


class TesterAuthTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.raw = RAW
        self.auth = TesterAuth(lambda: self.raw, lambda: self.now)

    def test_login_binds_server_session_and_opaque_token(self):
        token = self.auth.login("tester01", CODE, "browser-a")
        self.assertNotEqual(token, CODE)
        self.assertEqual(self.auth.identity(token, "browser-a"), "tester01")
        self.assertIsNone(self.auth.identity(token, "browser-b"))
        self.assertIsNone(self.auth.identity(CODE, "browser-a"))
        self.assertNotIn(token, self.auth._sessions)
        self.assertNotIn(CODE, repr(self.auth._sessions))

    def test_unknown_wrong_cross_account_and_unbounded_credentials_deny(self):
        for name, code in (("unknown", CODE), ("tester01", "b" * 43),
                           ("tester02", CODE), ("tester01", "x" * 10000), (None, None)):
            with self.assertRaises(TesterDenied):
                self.auth.login(name, code, "browser-a")
        self.assertFalse(self.auth._sessions)

    def test_malformed_or_duplicate_configuration_never_reopens_guest(self):
        bad = ("[]", "{}", "null", '{"tester01":5}', '{"ADMIN!":"' + "0" * 64 + '"}',
               '{"tester01":"' + "0" * 64 + '","tester01":"' + "1" * 64 + '"}',
               "x" * 4097, json.dumps({"test" + str(i): "0" * 64 for i in range(21)}))
        for raw in bad:
            with self.subTest(raw=raw[:30]):
                self.raw = raw
                self.assertTrue(self.auth.configured())
                with self.assertRaises(TesterDenied):
                    accounts(raw)
        self.raw = ""
        self.assertFalse(self.auth.configured())

    def test_expiry_config_rotation_removal_and_restart_revoke(self):
        token = self.auth.login("tester01", CODE, "browser-a")
        self.now += 3600
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        token = self.auth.login("tester01", CODE, "browser-a")
        self.raw = json.dumps({"tester01": code_hash("tester01", "c" * 43)})
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        token = self.auth.login("tester01", "c" * 43, "browser-a")
        self.raw = ""
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        fresh = TesterAuth(lambda: RAW)
        self.assertIsNone(fresh.identity(token, "browser-a"))

    def test_logout_and_relogin_invalidate_previous_token(self):
        first = self.auth.login("tester01", CODE, "browser-a")
        second = self.auth.login("tester01", CODE, "browser-a")
        self.assertIsNone(self.auth.identity(first, "browser-a"))
        self.auth.logout(second, "browser-b")
        self.assertEqual(self.auth.identity(second, "browser-a"), "tester01")
        self.auth.logout(second, "browser-a")
        self.assertIsNone(self.auth.identity(second, "browser-a"))

    def test_account_rate_survives_new_browsers_and_logout(self):
        for i in range(5):
            token = self.auth.login("tester01", CODE, "browser" + str(i))
            self.auth.logout(token, "browser" + str(i))
        with self.assertRaises(ResourceBusy):
            self.auth.login("tester01", CODE, "new-browser")
        self.now += 300
        token = self.auth.login("tester01", CODE, "new-browser")
        self.assertEqual(self.auth.identity(token, "new-browser"), "tester01")

    def test_parallel_login_attempts_do_not_exceed_shared_account_rate(self):
        def attempt(i):
            try:
                return self.auth.login("tester01", CODE, "browser" + str(i))
            except ResourceBusy:
                return None
        with ThreadPoolExecutor(max_workers=12) as pool:
            tokens = list(pool.map(attempt, range(30)))
        self.assertLessEqual(sum(t is not None for t in tokens), 5)
        self.assertLessEqual(len(self.auth._sessions), 5)

    def test_global_login_rate_cannot_be_bypassed_by_new_names(self):
        for i in range(30):
            with self.assertRaises(TesterDenied):
                self.auth.login("unknown" + str(i), CODE, "browser" + str(i))
        with self.assertRaises(ResourceBusy):
            self.auth.login("tester01", CODE, "new-browser")

    def test_session_capacity_denies_without_evicting_valid_sessions(self):
        with patch("tester_auth.MAX_SESSIONS", 2):
            a = self.auth.login("tester01", CODE, "browser-a")
            self.auth.login("tester01", CODE, "browser-b")
            with self.assertRaises(TesterDenied):
                self.auth.login("tester01", CODE, "browser-c")
            self.assertEqual(self.auth.identity(a, "browser-a"), "tester01")
            self.now += 3600
            self.auth.login("tester01", CODE, "browser-c")
            self.assertEqual(len(self.auth._sessions), 1)

    def test_testers_cannot_obtain_live_or_admin_authority(self):
        token = self.auth.login("tester01", CODE, "browser-a")
        identity = self.auth.identity(token, "browser-a")
        self.assertFalse(authenticated(identity))
        self.assertFalse(administrator(identity))
        with self.assertRaises(Denied):
            AccessPolicy().request(identity, "browser-a")
        with patch("demo_service.TESTERS", self.auth), \
                patch("demo_service.live_enabled", return_value=True), \
                patch("demo_service._execute") as execute:
            with self.assertRaises(Denied):
                DemoService().run("executive", [], session="browser-a", tester_token=token, live=True)
            execute.assert_not_called()

    def test_demo_rechecks_tester_session_and_shares_account_run_limits(self):
        a = self.auth.login("tester01", CODE, "browser-a")
        b = self.auth.login("tester01", CODE, "browser-b")
        service = DemoService(admission=Admission(Limits(subject_requests=1)))
        with patch("demo_service.TESTERS", self.auth), \
                patch("demo_service._execute", return_value={"results": {}, "grades": {}}) as execute:
            service.run("executive", [], session="browser-a", tester_token=a)
            with self.assertRaises(ResourceBusy):
                service.run("executive", [], session="browser-b", tester_token=b)
            self.auth.logout(b, "browser-b")
            with self.assertRaises(Denied):
                service.run("executive", [], session="browser-b", tester_token=b)
            with self.assertRaises(Denied):
                service.run("executive", [], session="new-browser", tester_token=a)
            self.assertEqual(execute.call_count, 1)

    def test_pack_has_distinct_codes_hashes_only_env_and_no_overwrite(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        from create_tester_pack import create_pack
        with tempfile.TemporaryDirectory() as directory:
            names = ["tester01", "tester02", "tester03"]
            create_pack(directory, names)
            env = (Path(directory) / "agents365-testers.env").read_text()
            private = (Path(directory) / "agents365-tester-access.txt").read_text()
            config = env.split("AGENTS365_TESTER_ACCOUNTS=", 1)[1].strip()
            codes = [line.split(": ", 1)[1] for line in private.splitlines() if line.startswith("Access code:")]
            self.assertEqual(len(set(codes)), 3)
            auth = TesterAuth(lambda: config)
            for name, code in zip(names, codes):
                self.assertNotIn(code, env)
                token = auth.login(name, code, name)
                self.assertEqual(auth.identity(token, name), name)
            with self.assertRaises(FileExistsError):
                create_pack(directory, names)
            self.assertEqual((Path(directory) / "agents365-tester-access.txt").read_text(), private)
        with self.assertRaises(ValueError):
            create_pack(Path(__file__).resolve().parents[2] / "private", names)
