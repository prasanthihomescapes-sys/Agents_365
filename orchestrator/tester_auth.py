"""Demo-only bearer codes, independent of OIDC/live authorization. No passwords."""
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

from resource_policy import Admission, Limits

ENV = "AGENTS365_TESTER_ACCOUNTS"
MAX_ACCOUNTS = 20
MAX_SESSIONS = 128
SESSION_SECONDS = 3600
_NAME = re.compile(r"[a-z][a-z0-9_-]{2,31}\Z")
_CODE = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_HASH = re.compile(r"[a-f0-9]{64}\Z")


class TesterDenied(RuntimeError):
    pass


def code_hash(username, code):
    # Only generated 256-bit random codes are supported, never human passwords.
    return hashlib.sha256(("agents365-tester-v1\0" + username + "\0" + code).encode()).hexdigest()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate account")
        result[key] = value
    return result


def accounts(raw):
    if not isinstance(raw, str) or not 1 <= len(raw) <= 4096:
        raise TesterDenied("Tester access unavailable")
    try:
        value = json.loads(raw, object_pairs_hook=_pairs)
        if (not isinstance(value, dict) or not 1 <= len(value) <= MAX_ACCOUNTS or
                any(not _NAME.fullmatch(k) or not isinstance(v, str) or
                    not _HASH.fullmatch(v) for k, v in value.items())):
            raise ValueError("Invalid account configuration")
        return value
    except (ValueError, TypeError, RecursionError) as exc:
        raise TesterDenied("Tester access unavailable") from exc


@dataclass(frozen=True)
class _Session:
    username: str
    browser_hash: str
    config_hash: str
    expires: float


class TesterAuth:
    def __init__(self, config=None, clock=time.monotonic, admission=None):
        self.config = config or (lambda: os.getenv(ENV, ""))
        self.clock = clock
        self.admission = admission or Admission(Limits(
            requests=30, session_requests=5, subject_requests=5,
            window_seconds=300, tracked_identities=256), clock=clock)
        self._lock = threading.Lock()
        self._sessions = {}

    def configured(self):
        # A malformed nonempty configuration must not reopen anonymous entry.
        return bool(self.config())

    @staticmethod
    def _digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    def _prune(self, config_hash):
        now = self.clock()
        self._sessions = {key: value for key, value in self._sessions.items()
                          if value.expires > now and value.config_hash == config_hash}

    def login(self, username, code, browser):
        name = username if isinstance(username, str) and _NAME.fullmatch(username) else "unknown"
        with self.admission.admit(browser, "tester-login:" + name):
            raw = self.config()
            configured = accounts(raw)
            valid_code = isinstance(code, str) and bool(_CODE.fullmatch(code))
            actual = code_hash(name, code if valid_code else "invalid")
            expected = configured.get(name, "0" * 64)
            matches = hmac.compare_digest(actual, expected)
            if not valid_code or name not in configured or not matches:
                raise TesterDenied("Username or access code not accepted")
            config_hash = self._digest(raw)
            browser_hash = self._digest(browser)
            with self._lock:
                self._prune(config_hash)
                # Replace only sessions for this server-owned browser session.
                self._sessions = {k: v for k, v in self._sessions.items()
                                  if v.browser_hash != browser_hash}
                if len(self._sessions) >= MAX_SESSIONS:
                    raise TesterDenied("Tester session capacity reached")
                token = secrets.token_urlsafe(32)
                self._sessions[self._digest(token)] = _Session(
                    name, browser_hash, config_hash, self.clock() + SESSION_SECONDS)
                return token

    def identity(self, token, browser):
        if (not isinstance(token, str) or not _CODE.fullmatch(token) or
                not isinstance(browser, str) or not 1 <= len(browser) <= 255):
            return None
        raw = self.config()
        try:
            accounts(raw)
        except TesterDenied:
            return None
        with self._lock:
            self._prune(self._digest(raw))
            entry = self._sessions.get(self._digest(token))
            if entry and hmac.compare_digest(entry.browser_hash, self._digest(browser)):
                return entry.username
        return None

    def logout(self, token, browser):
        if self.identity(token, browser):
            with self._lock:
                self._sessions.pop(self._digest(token), None)


TESTERS = TesterAuth()
