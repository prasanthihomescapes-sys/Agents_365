"""Bounded, process-local admission for public demo work; no waiting queue."""
from collections import OrderedDict, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import json
import math
import threading
import time


class ResourceBusy(RuntimeError):
    def __init__(self, reason, retry_after=1):
        super().__init__(reason)
        self.retry_after = max(1, math.ceil(retry_after))


@dataclass(frozen=True)
class Limits:
    concurrent: int = 2
    session_concurrent: int = 1
    subject_concurrent: int = 1
    requests: int = 30
    session_requests: int = 6
    subject_requests: int = 12
    window_seconds: int = 60
    tracked_identities: int = 512

    def __post_init__(self):
        for value in vars(self).values():
            if type(value) is not int or not 1 <= value <= 4096:
                raise ValueError("Resource limits must be bounded positive integers")


@dataclass
class _Usage:
    times: deque = field(default_factory=deque)
    active: int = 0


class Admission:
    def __init__(self, limits=None, clock=time.monotonic):
        self.limits = limits or Limits()
        self.clock = clock
        self._lock = threading.Lock()
        self._global = _Usage()
        self._identities = {}

    @staticmethod
    def _key(kind, identity):
        if not isinstance(identity, str) or not 1 <= len(identity) <= 255:
            raise ValueError("Bounded server identity required")
        return kind + hashlib.sha256(identity.encode()).hexdigest()

    @contextmanager
    def admit(self, session, subject=None):
        # Caller supplies server session and a policy-validated subject/rate key.
        keys = [self._key("session:", session)]
        if subject is not None:
            keys.append(self._key("subject:", subject))
        lim = self.limits
        with self._lock:
            now = self.clock()
            for usage in [self._global, *self._identities.values()]:
                while usage.times and usage.times[0] <= now - lim.window_seconds:
                    usage.times.popleft()
            self._identities = {k: v for k, v in self._identities.items()
                                if v.active or v.times}
            usages = [self._global] + [self._identities.get(k, _Usage()) for k in keys]
            rates = (lim.requests, lim.session_requests, lim.subject_requests)
            caps = (lim.concurrent, lim.session_concurrent, lim.subject_concurrent)
            for usage, rate, cap in zip(usages, rates, caps):
                if len(usage.times) >= rate:
                    raise ResourceBusy("Demo rate limit reached",
                                       usage.times[0] + lim.window_seconds - now)
                if usage.active >= cap:
                    raise ResourceBusy("Demo capacity is busy")
            missing = sum(k not in self._identities for k in keys)
            if len(self._identities) + missing > lim.tracked_identities:
                # Never evict active or rate-limited identities to admit new ones.
                raise ResourceBusy("Demo identity capacity is busy", lim.window_seconds)
            for key, usage in zip(keys, usages[1:]):
                self._identities[key] = usage
            for usage in usages:
                usage.times.append(now)
                usage.active += 1
        try:
            yield
        finally:
            with self._lock:
                for usage in usages:
                    usage.active -= 1


class FixtureCache:
    """Immutable JSON bytes, bounded LRU; reject concurrent fills, never queue."""
    def __init__(self, max_entries=8, max_bytes=524288, entry_bytes=131072, max_fills=2):
        for value in (max_entries, max_bytes, entry_bytes, max_fills):
            if type(value) is not int or value < 1:
                raise ValueError("Positive cache limits required")
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.entry_bytes = min(entry_bytes, max_bytes)
        self.max_fills = max_fills
        self._entries = OrderedDict()
        self._filling = set()
        self._bytes = 0
        self._lock = threading.Lock()

    def get_or_compute(self, key, compute, cacheable):
        # Keys come only from the fixed-fixture service, never a user payload.
        with self._lock:
            raw = self._entries.get(key)
            if raw is not None:
                self._entries.move_to_end(key)
            else:
                if key in self._filling or len(self._filling) >= self.max_fills:
                    raise ResourceBusy("Fixture preparation is busy")
                self._filling.add(key)
        if raw is not None:
            return json.loads(raw), True
        try:
            result = compute()
            if cacheable(result):
                raw = json.dumps(result, sort_keys=True, allow_nan=False).encode()
                if len(raw) <= self.entry_bytes:
                    with self._lock:
                        while self._entries and (len(self._entries) >= self.max_entries or
                                                 self._bytes + len(raw) > self.max_bytes):
                            _, evicted = self._entries.popitem(last=False)
                            self._bytes -= len(evicted)
                        self._entries[key] = raw
                        self._bytes += len(raw)
                    return json.loads(raw), False
            return result, False
        finally:
            with self._lock:
                self._filling.remove(key)
