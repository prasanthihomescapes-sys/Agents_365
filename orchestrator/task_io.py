"""Host-side purpose and provenance gate for task I/O. Never pass it to a worker."""
from dataclasses import dataclass
from enum import Enum
import math
from threading import RLock
import time
from uuid import UUID, uuid4


class Source(Enum):
    PATCH_REPLAY = "patch_replay"
    GMAIL = "gmail"


class Action(Enum):
    PROPOSE_PATCH = "propose_patch"
    SEARCH = "search"
    READ = "read"
    SEND = "send"
    RETAIN = "retain"
    NOTIFY = "notify"


class AccessDenied(ValueError):
    pass


@dataclass(frozen=True)
class Grant:
    source: Source
    action: Action
    target: str

    def __post_init__(self):
        if type(self.source) is not Source or type(self.action) is not Action:
            raise ValueError("Unknown I/O scope.")
        if type(self.target) is not str or not 1 <= len(self.target) <= 256:
            raise ValueError("Missing I/O target.")


class TaskIO:
    """One task only. Construct from trusted, already-approved control-plane state.

    Connection and sink callbacks stay in the host. Agent inputs can request operations
    but cannot construct a grant, register a callback, or supply a trusted value envelope.
    """

    def __init__(self, *, grants, expires_at, handlers, audit, wall=time.time, monotonic=time.monotonic):
        if type(expires_at) not in (int, float) or not math.isfinite(expires_at):
            raise ValueError("Task scope requires a deadline.")
        grants = tuple(grants)
        if any(type(grant) is not Grant for grant in grants):
            raise ValueError("Task scope requires exact grants.")
        self._grants = frozenset(grants)
        self._handlers = dict(handlers)
        self._audit = audit
        self._wall, self._monotonic = wall, monotonic
        self._expires = expires_at
        self._deadline = monotonic() + max(0, expires_at - wall())
        self._closed = False
        self._values = {}
        self._lock = RLock()

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        self.close()

    def close(self):
        with self._lock:
            self._closed = True
            self._values.clear()

    def _deny(self, source, action, reason):
        # No target, source ID, subject, prompt, payload, or identifier supplied
        # by the caller belongs in denial/audit records.
        self._audit({"source": source.value if type(source) is Source else "unknown",
                     "action": action.value if type(action) is Action else "unknown",
                     "outcome": "denied", "reason": reason})
        raise AccessDenied(reason)

    def _require(self, source, action, target):
        if (self._closed or self._wall() >= self._expires or self._monotonic() >= self._deadline):
            self._deny(source, action, "task_inactive")
        try:
            grant = Grant(source, action, target)
        except ValueError:
            self._deny(source, action, "scope_missing")
        if grant not in self._grants:
            self._deny(source, action, "scope_missing")
        handler = self._handlers.get(grant)
        if not callable(handler):
            self._deny(source, action, "handler_missing")
        return handler

    def check(self, source, action, target):
        """Check scope for an already-journaled operation without invoking its handler."""
        with self._lock:
            self._require(source, action, target)

    def request(self, source, action, target, request):
        """Check before looking at request data or calling the connector."""
        with self._lock:
            if type(action) is not Action or action in (Action.RETAIN, Action.NOTIFY):
                self._deny(source, action, "unsupported_operation")
            handler = self._require(source, action, target)
            value = handler(request)
            # Discard results that arrive after the task deadline.
            self._require(source, action, target)
            handle = uuid4()
            self._values[handle] = (source, value)
            return handle

    def read_local_result(self, handle):
        """Host Builder handoff only; never unwrap connector data for a worker."""
        with self._lock:
            source, value = self._values.get(handle, (None, None)) if type(handle) is UUID else (None, None)
            if source is not Source.PATCH_REPLAY:
                self._deny(source, Action.READ, "provenance_missing")
            if self._closed or self._wall() >= self._expires or self._monotonic() >= self._deadline:
                self._deny(source, Action.READ, "task_inactive")
            return value

    def deliver(self, handle, action, target):
        """Store or notify only from this task's verified collection, with separate consent."""
        with self._lock:
            if type(action) is not Action or action not in (Action.RETAIN, Action.NOTIFY):
                self._deny(None, action, "unsupported_operation")
            if type(handle) is not UUID or handle not in self._values:
                self._deny(None, action, "provenance_missing")
            source, value = self._values[handle]
            sink = self._require(source, action, target)
            return sink(value)

    def background_notice(self, source, target, reference):
        """A background hint is not evidence. Re-fetch only with this task's permission."""
        return self.request(source, Action.READ, target, reference)
