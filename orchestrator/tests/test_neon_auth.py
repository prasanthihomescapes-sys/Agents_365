import copy
from dataclasses import replace
from datetime import datetime, timezone
import json
import ssl
import threading
import unittest
from unittest.mock import patch, MagicMock

from access_policy import AccessPolicy, Denied, authenticated, administrator
from demo_service import DemoService
from neon_auth import (COOKIE, MAX_RESPONSE, MAX_SESSIONS, Config, NeonAuth, NeonDenied,
                       decode_response, request, verified_identity)
from resource_policy import Admission, Limits, ResourceBusy

URL = "https://ep-fixture.neonauth.c-5.ap-southeast-1.aws.neon.tech/agents365/auth"
EMAIL = "owner@example.test"
PASSWORD = "fictional-password-only"
UID = "fixture-user-01"
NOW = 2000000000


def session_data():
    return {"user": {"id": UID, "email": EMAIL, "emailVerified": True},
            "session": {"id": "fixture-session", "userId": UID,
                        "expiresAt": datetime.fromtimestamp(NOW + 3600, timezone.utc).isoformat()}}


class Provider:
    def __init__(self):
        self.data = session_data()
        self.paths = []
        self.cookies = []
        self.fail = False
        self.on_read = None

    def __call__(self, cfg, path, body=None, cookie=None):
        self.paths.append(path)
        self.cookies.append(cookie)
        if self.fail:
            raise NeonDenied("Synthetic provider outage")
        if path == "/sign-in/email":
            return {"user": {"emailVerified": True, "role": "admin"}}, "fictional.signed-cookie"
        if path.startswith("/get-session"):
            if self.on_read:
                self.on_read()
            return copy.deepcopy(self.data), None
        return {"status": True}, None


class NeonAuthTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Config(URL, "https://agents365.example.test", EMAIL, UID, False)
        self.now = [0.0]
        self.provider = Provider()
        self.auth = NeonAuth(lambda: self.cfg, self.provider, lambda: self.now[0], lambda: NOW)

    def login(self, browser="browser-a"):
        return self.auth.login(EMAIL, PASSWORD, browser)

    def test_verified_account_requires_email_and_explicit_user_pin(self):
        token = self.login()
        identity = self.auth.identity(token, "browser-a")
        self.assertTrue(self.auth.administrator(identity))
        self.assertTrue(identity.subject.startswith("neon:"))
        self.cfg = replace(self.cfg, admin_id="")
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        identity = self.auth.identity(self.login(), "browser-a")
        self.assertFalse(self.auth.administrator(identity))
        self.assertEqual(self.cfg.admin_id, "")

    def test_provider_admin_role_and_signin_body_cannot_bypass_verification(self):
        for value in (False, "true", 1, None):
            with self.subTest(value=value):
                self.provider.data["user"]["emailVerified"] = value
                with self.assertRaises(NeonDenied):
                    self.login()
        self.assertEqual(self.auth._sessions, {})

    def test_recreated_email_with_another_user_id_is_not_admin(self):
        self.provider.data["user"]["id"] = "different-user"
        self.provider.data["session"]["userId"] = "different-user"
        with self.assertRaises(NeonDenied):
            self.login()

    def test_claim_mismatch_expiry_ban_and_wrong_email_fail_closed(self):
        mutations = [("session", "userId", "wrong"), ("user", "email", "other@example.test"),
                     ("user", "banned", True), ("user", "id", "x" * 129),
                     ("session", "expiresAt", "2020-01-01T00:00:00Z"),
                     ("session", "expiresAt", "2099-01-01T00:00:00Z"),
                     ("session", "expiresAt", "2030-01-01T00:00:00")]
        for group, key, value in mutations:
            data = session_data()
            data[group][key] = value
            with self.subTest(group=group, key=key, value=value), self.assertRaises(NeonDenied):
                verified_identity(data, self.cfg, NOW)

    def test_unknown_email_and_invalid_password_do_not_reach_provider(self):
        for email, password in [("attacker@example.test", PASSWORD), (EMAIL, "short"),
                                (EMAIL, "a" * 129), (EMAIL, 42), (EMAIL, None)]:
            with self.assertRaises(NeonDenied):
                self.auth.login(email, password, "browser")
        self.assertEqual(self.provider.paths, [])

    def test_browser_binding_logout_and_relogin_invalidate_old_tokens(self):
        old = self.login()
        self.assertIsNone(self.auth.identity(old, "other-browser"))
        self.auth.logout(old, "other-browser")
        self.assertIsNotNone(self.auth.identity(old, "browser-a"))
        current = self.login()
        self.assertIsNone(self.auth.identity(old, "browser-a"))
        self.auth.logout(current, "browser-a")
        self.assertIsNone(self.auth.identity(current, "browser-a"))
        self.assertIn("/sign-out", self.provider.paths)

    def test_expiry_restart_and_config_rotation_end_sessions(self):
        token = self.login()
        restarted = NeonAuth(lambda: self.cfg, self.provider, lambda: self.now[0], lambda: NOW)
        self.assertIsNone(restarted.identity(token, "browser-a"))
        self.now[0] = 901
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        token = self.login()
        self.cfg = replace(self.cfg, url=URL.replace("ep-fixture", "ep-other"))
        before = len(self.provider.paths)
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        self.assertEqual(len(self.provider.paths), before)

    def test_provider_revocation_and_outage_invalidate_locally(self):
        token = self.login()
        self.provider.data = None
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        self.provider.data = session_data()
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        token = self.login()
        self.provider.fail = True
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        self.provider.fail = False
        self.assertIsNone(self.auth.identity(token, "browser-a"))

    def test_logout_during_revalidation_cannot_restore_authority(self):
        token = self.login()
        self.provider.on_read = lambda: self.auth.logout(token, "browser-a")
        self.assertIsNone(self.auth.identity(token, "browser-a"))
        self.assertEqual(self.auth._sessions, {})

    def test_logout_outage_still_invalidates_locally(self):
        token = self.login()
        self.provider.fail = True
        self.auth.logout(token, "browser-a")
        self.provider.fail = False
        self.assertIsNone(self.auth.identity(token, "browser-a"))

    def test_enrollment_requires_flag_and_never_creates_authority(self):
        with self.assertRaises(NeonDenied):
            self.auth.enroll(EMAIL, PASSWORD, "browser-a")
        self.cfg = replace(self.cfg, enrollment=True, admin_id="")
        self.auth.enroll(EMAIL, PASSWORD, "browser-a")
        self.auth.verify_email(EMAIL, "123456", "browser-a")
        self.auth.resend(EMAIL, "browser-a")
        self.assertEqual(self.auth._sessions, {})
        self.cfg = replace(self.cfg, admin_id=UID)
        with self.assertRaises(NeonDenied):
            self.auth.enroll(EMAIL, PASSWORD, "browser-b")

    def test_email_sending_and_wrong_codes_are_bounded(self):
        self.cfg = replace(self.cfg, enrollment=True, admin_id="")
        for i in range(6):
            self.auth.resend(EMAIL, "browser-" + str(i))
        with self.assertRaises(ResourceBusy):
            self.auth.resend(EMAIL, "new-browser")
        self.assertEqual(len(self.provider.paths), 6)
        with self.assertRaises(NeonDenied):
            self.auth.verify_email(EMAIL, "not-a-code", "browser-a")

    def test_login_attempt_limits_apply_across_browser_resets(self):
        for i in range(10):
            with self.assertRaises(NeonDenied):
                self.auth.login(EMAIL, "wrong", "browser-" + str(i))
        with self.assertRaises(ResourceBusy):
            self.login("new-browser")
        self.assertEqual(self.provider.paths, [])

    def test_concurrent_login_does_not_create_a_waiting_queue(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(cfg, path, body=None, cookie=None):
            if path == "/sign-in/email":
                entered.set()
                release.wait(3)
            return self.provider(cfg, path, body, cookie)
        self.auth.transport = blocked
        errors = []
        def worker():
            try:
                self.login()
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=worker)
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            with self.assertRaises(ResourceBusy):
                self.login("browser-b")
        finally:
            release.set()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

    def test_session_capacity_is_bounded_without_evicting_active_users(self):
        self.auth.attempts = Admission(Limits(requests=4096, session_requests=4096, subject_requests=4096),
                                       clock=lambda: self.now[0])
        first = self.login("b0")
        for i in range(1, MAX_SESSIONS):
            self.login("b" + str(i))
        before = len(self.provider.paths)
        with self.assertRaises(NeonDenied):
            self.login("overflow")
        self.assertEqual(len(self.provider.paths), before)
        self.assertIsNotNone(self.auth.identity(first, "b0"))

    def test_neon_and_admin_identity_never_authorize_live_or_local_approval(self):
        token = self.login()
        identity = self.auth.identity(token, "browser-a")
        self.assertTrue(self.auth.administrator(identity))
        self.assertFalse(authenticated(identity))
        self.assertFalse(administrator(identity))
        policy = AccessPolicy()
        with self.assertRaises(Denied):
            policy.request(identity, "browser-a")
        with self.assertRaises(Denied):
            policy.decide(identity, "grant", True)
        with patch("demo_service.NEON", self.auth), patch("demo_service._execute") as execute:
            with self.assertRaises(Denied):
                DemoService().run("enterprise", [], session="browser-a", neon_token=token, live=True)
            with self.assertRaises(Denied):
                DemoService().run("enterprise", [], session="other-browser", neon_token=token)
            execute.assert_not_called()

    def test_transport_rejects_redirects_duplicate_json_oversize_and_insecure_cookie(self):
        headers = [("Content-Type", "application/json")]
        bad = [(302, headers, b"{}"), (200, headers, b'{"user":1,"user":2}'),
               (200, headers, b" " * (MAX_RESPONSE + 1)), (200, [], b"{}"),
               (200, headers, b'{"x":NaN}'),
               (200, headers + [("Set-Cookie", COOKIE + "=token; Secure")], b"{}")]
        for status, h, raw in bad:
            with self.subTest(status=status, size=len(raw)), self.assertRaises(NeonDenied):
                decode_response(status, h, raw)
        value, cookie = decode_response(200, headers + [("Set-Cookie", COOKIE +
                                        "=signed.cookie; Secure; HttpOnly; SameSite=None")], b"{}")
        self.assertEqual(value, {})
        self.assertEqual(cookie, "signed.cookie")

    def test_https_endpoint_and_error_redaction(self):
        for url in [URL.replace("https:", "http:"), URL + "?override=x", URL + "/../evil",
                    URL.replace("ep-fixture", "user:password@ep-fixture"),
                    "https://127.0.0.1/agents365/auth", URL.replace(".tech/", ".tech.evil.test/")]:
            with self.subTest(url=url), self.assertRaises(NeonDenied):
                replace(self.cfg, url=url)
        with patch("neon_auth.HTTPSConnection", side_effect=OSError(PASSWORD)):
            with self.assertRaises(NeonDenied) as caught:
                request(self.cfg, "/sign-in/email", {"password": PASSWORD})
            self.assertNotIn(PASSWORD, str(caught.exception))
            self.assertTrue(caught.exception.__suppress_context__)
        with patch("neon_auth.HTTPSConnection") as transport:
            with self.assertRaises(NeonDenied):
                request(self.cfg, "/admin/create-user", {})
            transport.assert_not_called()

    def test_http_session_request_verifies_tls_and_sends_only_pinned_cookie(self):
        conn = MagicMock()
        response = conn.getresponse.return_value
        response.status = 200
        response.getheaders.return_value = [("Content-Type", "application/json")]
        response.read1.side_effect = [json.dumps(session_data()).encode(), b""]
        with patch("neon_auth.HTTPSConnection", return_value=conn) as factory:
            data, cookie = request(self.cfg, "/get-session?disableCookieCache=true", cookie="signed.fixture")
        self.assertEqual(data["user"]["id"], UID)
        self.assertIsNone(cookie)
        context = factory.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(conn.request.call_args.args[:2],
                         ("GET", "/agents365/auth/get-session?disableCookieCache=true"))
        self.assertEqual(conn.request.call_args.kwargs["headers"]["Cookie"], COOKIE + "=signed.fixture")
        conn.close.assert_called_once()

    def test_http_deadline_and_stream_size_fail_closed_without_response_leak(self):
        for oversized in (False, True):
            conn = MagicMock()
            response = conn.getresponse.return_value
            response.status = 200
            response.read1.return_value = b"x" * (MAX_RESPONSE + 1)
            with patch("neon_auth.HTTPSConnection", return_value=conn), \
                    patch("neon_auth.time.monotonic", side_effect=[0, 0 if oversized else 9]):
                with self.assertRaises(NeonDenied):
                    request(self.cfg, "/get-session?disableCookieCache=true", cookie="signed.fixture")
            conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
