"""Bounded Neon email sessions. These identities are never live Principals."""
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import hmac
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import os
import re
import secrets
import ssl
import threading
import time
from urllib.parse import urlsplit

from resource_policy import Admission, Limits, ResourceBusy

URL_ENV = "AGENTS365_NEON_AUTH_URL"
COOKIE = "__Secure-neon-auth.session_token"
MAX_RESPONSE = 65536
MAX_SESSIONS = 128
TTL = 900
_NO_PASSWORD = object()
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_COOKIE_VALUE = re.compile(r"[A-Za-z0-9_.%~-]{1,4096}\Z")
_HOST = re.compile(r"ep-[a-z0-9-]+\.neonauth\.c-[0-9]+\.[a-z0-9-]+\.aws\.neon\.tech\Z")
PATHS = {"/sign-in/email", "/sign-up/email", "/email-otp/verify-email",
         "/email-otp/send-verification-otp", "/get-session?disableCookieCache=true", "/sign-out"}


class NeonDenied(RuntimeError):
    """Safe error: never attach provider responses or credential-bearing causes."""


@dataclass(frozen=True)
class Config:
    url: str
    origin: str
    email: str
    admin_id: str = ""
    enrollment: bool = False

    def __post_init__(self):
        u, origin = urlsplit(self.url), urlsplit(self.origin)
        if (u.scheme != "https" or not _HOST.fullmatch(u.netloc) or
                not re.fullmatch(r"/[A-Za-z0-9_-]{1,63}/auth", u.path) or u.query or u.fragment or
                origin.scheme != "https" or not re.fullmatch(r"[a-z0-9.-]+", origin.netloc) or
                origin.path or origin.query or origin.fragment or
                not re.fullmatch(r"[^\s@]{1,64}@[^\s@]{1,253}", self.email) or
                self.email != self.email.casefold() or
                (self.admin_id and not _ID.fullmatch(self.admin_id)) or type(self.enrollment) is not bool):
            raise NeonDenied("Email sign-in configuration unavailable")


def configuration():
    try:
        enrollment = os.getenv("AGENTS365_NEON_ENROLLMENT_ENABLED", "0")
        if enrollment not in ("0", "1"):
            raise ValueError()
        return Config(os.getenv(URL_ENV, ""), os.getenv("AGENTS365_NEON_AUTH_ORIGIN", ""),
                      os.getenv("AGENTS365_SUPER_ADMIN_EMAIL", "").strip().casefold(),
                      os.getenv("AGENTS365_NEON_ADMIN_USER_ID", ""), enrollment == "1")
    except (ValueError, TypeError):
        raise NeonDenied("Email sign-in configuration unavailable") from None


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def decode_response(status, headers, raw):
    """Parse only the documented JSON and signed session cookie; reject redirects."""
    try:
        if status != 200 or len(raw) > MAX_RESPONSE:
            raise ValueError()
        types = [v for k, v in headers if k.lower() == "content-type"]
        if len(types) != 1 or types[0].split(";", 1)[0].strip() != "application/json":
            raise ValueError()
        value = json.loads(raw, object_pairs_hook=_pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if not isinstance(value, (dict, type(None))):
            raise ValueError()
        cookie = None
        for key, val in headers:
            if key.lower() != "set-cookie":
                continue
            if len(val) > 8192:
                raise ValueError()
            parsed = SimpleCookie()
            parsed.load(val)
            if COOKIE in parsed:
                part = parsed[COOKIE]
                if (cookie is not None or not part["secure"] or not part["httponly"] or
                        not _COOKIE_VALUE.fullmatch(part.value)):
                    raise ValueError()
                cookie = part.value
        return value, cookie
    except Exception:
        raise NeonDenied("Email sign-in unavailable or details not accepted") from None


def request(config, path, body=None, cookie=None):
    """Direct TLS, no redirects/proxy credentials/retries; bounded network response."""
    if path not in PATHS or (cookie is not None and not _COOKIE_VALUE.fullmatch(cookie)):
        raise NeonDenied("Email request unavailable")
    conn = None
    try:
        payload = json.dumps(body).encode() if body is not None else None
        if payload is not None and len(payload) > 4096:
            raise ValueError()
        u = urlsplit(config.url)
        headers = {"Accept": "application/json", "Origin": config.origin,
                   "Content-Type": "application/json", "User-Agent": "Agents365-email-auth/1"}
        if cookie:
            headers["Cookie"] = COOKIE + "=" + cookie
        conn = HTTPSConnection(u.hostname, timeout=3, context=ssl.create_default_context())
        deadline = time.monotonic() + 8
        conn.request("POST" if body is not None else "GET", u.path + path, body=payload, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError()
        chunks, size = [], 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError()
            if conn.sock:
                conn.sock.settimeout(min(3, remaining))
            chunk = response.read1(min(4096, MAX_RESPONSE + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size > MAX_RESPONSE:
                raise ValueError()
        return decode_response(response.status, response.getheaders(), b"".join(chunks))
    except Exception:
        raise NeonDenied("Email sign-in unavailable or details not accepted") from None
    finally:
        if conn:
            conn.close()


@dataclass(frozen=True)
class EmailIdentity:
    user_id: str
    email: str
    issuer: str
    expires: float

    @property
    def subject(self):
        return "neon:" + hashlib.sha256(self.issuer.encode()).hexdigest() + ":" + self.user_id


def verified_identity(data, config, now):
    try:
        user, session = data["user"], data["session"]
        uid, email = user["id"], user["email"]
        expiry = datetime.fromisoformat(session["expiresAt"].replace("Z", "+00:00"))
        if (not isinstance(uid, str) or not _ID.fullmatch(uid) or
                not isinstance(email, str) or email.casefold() != config.email or
                user.get("emailVerified") is not True or user.get("banned", False) is not False or
                session["userId"] != uid or not isinstance(session["id"], str) or
                not _ID.fullmatch(session["id"]) or expiry.tzinfo is None or
                not now < expiry.timestamp() <= now + 31 * 86400):
            raise ValueError()
        return EmailIdentity(uid, email.casefold(), config.url, expiry.timestamp())
    except Exception:
        raise NeonDenied("Verified email session required") from None


@dataclass(frozen=True)
class _Session:
    browser: str
    config: Config
    expires: float
    user_id: str
    cookie: str = field(repr=False)


class NeonAuth:
    def __init__(self, config=configuration, transport=request, clock=time.monotonic,
                 wall=time.time, admission=None):
        self.config, self.transport, self.clock, self.wall = config, transport, clock, wall
        self.attempts = admission or Admission(Limits(requests=30, session_requests=10,
                                                     subject_requests=10, window_seconds=300), clock=clock)
        self.mail = Admission(Limits(requests=6, session_requests=3, subject_requests=6,
                                    window_seconds=3600), clock=clock)
        self.reads = Admission(Limits(requests=120, session_requests=30, subject_requests=120), clock=clock)
        self._lock = threading.Lock()
        self._sessions = {}

    @staticmethod
    def configured():
        return bool(os.getenv(URL_ENV, ""))

    @staticmethod
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    def _credentials(self, email, password=_NO_PASSWORD):
        cfg = self.config()
        if (not isinstance(email, str) or len(email) > 320 or email.strip().casefold() != cfg.email or
                (password is not _NO_PASSWORD and (not isinstance(password, str) or not 12 <= len(password) <= 128))):
            raise NeonDenied("Email sign-in unavailable or details not accepted")
        return cfg

    def _prune(self, cfg):
        self._sessions = {k: v for k, v in self._sessions.items()
                          if v.expires > self.clock() and v.config == cfg}

    def enroll(self, email, password, browser):
        with self.attempts.admit(browser, "email-account"):
            cfg = self._credentials(email, password)
            if not cfg.enrollment or cfg.admin_id:
                raise NeonDenied("Account setup is closed")
            with self.mail.admit(browser, "email-account"):
                self.transport(cfg, "/sign-up/email", {"email": cfg.email, "password": password,
                                                       "name": "Agents365 administrator"})

    def resend(self, email, browser):
        with self.attempts.admit(browser, "email-account"):
            cfg = self._credentials(email)
            if not cfg.enrollment or cfg.admin_id:
                raise NeonDenied("Account setup is closed")
            with self.mail.admit(browser, "email-account"):
                self.transport(cfg, "/email-otp/send-verification-otp",
                               {"email": cfg.email, "type": "email-verification"})

    def verify_email(self, email, code, browser):
        with self.attempts.admit(browser, "email-account"):
            cfg = self._credentials(email)
            if (not cfg.enrollment or cfg.admin_id or not isinstance(code, str) or
                    not re.fullmatch(r"[0-9]{6}", code)):
                raise NeonDenied("Email verification unavailable")
            # Verification never creates a local session or administrator capability.
            self.transport(cfg, "/email-otp/verify-email", {"email": cfg.email, "otp": code})

    def login(self, email, password, browser):
        with self.attempts.admit(browser, "email-account"):
            cfg = self._credentials(email, password)
            with self._lock:
                self._prune(cfg)
                if len(self._sessions) >= MAX_SESSIONS:
                    raise NeonDenied("Email session capacity reached")
            _, cookie = self.transport(cfg, "/sign-in/email",
                                       {"email": cfg.email, "password": password, "rememberMe": False})
            if not isinstance(cookie, str) or not _COOKIE_VALUE.fullmatch(cookie):
                raise NeonDenied("Verified email session required")
            data, _ = self.transport(cfg, "/get-session?disableCookieCache=true", cookie=cookie)
            identity = verified_identity(data, cfg, self.wall())
            if cfg.admin_id and identity.user_id != cfg.admin_id:
                raise NeonDenied("Pinned account required")
            with self._lock:
                if self.config() != cfg:
                    raise NeonDenied("Email configuration changed")
                self._prune(cfg)
                browser_hash = self.digest(browser)
                self._sessions = {k: v for k, v in self._sessions.items() if v.browser != browser_hash}
                if len(self._sessions) >= MAX_SESSIONS:
                    raise NeonDenied("Email session capacity reached")
                token = secrets.token_urlsafe(32)
                expiry = self.clock() + min(TTL, identity.expires - self.wall())
                self._sessions[self.digest(token)] = _Session(browser_hash, cfg, expiry, identity.user_id, cookie)
                return token

    def identity(self, token, browser):
        if (not isinstance(token, str) or not _TOKEN.fullmatch(token) or
                not isinstance(browser, str) or not 1 <= len(browser) <= 255):
            return None
        try:
            cfg = self.config()
            key, bh = self.digest(token), self.digest(browser)
            with self._lock:
                self._prune(cfg)
                entry = self._sessions.get(key)
                if not entry or not hmac.compare_digest(entry.browser, bh):
                    return None
            with self.reads.admit(browser, "email-account"):
                data, _ = self.transport(cfg, "/get-session?disableCookieCache=true", cookie=entry.cookie)
                identity = verified_identity(data, cfg, self.wall())
                if identity.user_id != entry.user_id or (cfg.admin_id and identity.user_id != cfg.admin_id):
                    raise NeonDenied("Pinned account required")
            with self._lock:
                if (self._sessions.get(key) is not entry or self.clock() >= entry.expires or
                        self.config() != cfg):
                    return None
            return identity
        except (NeonDenied, ResourceBusy):
            # Outage, revocation or rate exhaustion ends local authority, not cached access.
            with self._lock:
                self._sessions.pop(self.digest(token), None)
            return None

    def administrator(self, identity):
        try:
            cfg = self.config()
            return bool(isinstance(identity, EmailIdentity) and cfg.admin_id and
                        identity.issuer == cfg.url and identity.email == cfg.email and
                        identity.user_id == cfg.admin_id and identity.expires > self.wall())
        except NeonDenied:
            return False

    def logout(self, token, browser):
        if not isinstance(token, str) or not _TOKEN.fullmatch(token) or not isinstance(browser, str):
            return
        with self._lock:
            key = self.digest(token)
            entry = self._sessions.get(key)
            if not entry or not hmac.compare_digest(entry.browser, self.digest(browser)):
                return
            self._sessions.pop(key, None)
        try:
            # Never send an old provider cookie to a changed endpoint.
            with self.reads.admit(browser, "email-account"):
                self.transport(entry.config, "/sign-out", {}, cookie=entry.cookie)
        except (NeonDenied, ResourceBusy):
            pass  # Local token is already irrevocably invalidated.


NEON = NeonAuth()
