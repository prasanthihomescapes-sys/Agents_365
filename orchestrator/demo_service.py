"""Only fixed fictional transactions may enter the shared public demo cache."""
from contextlib import nullcontext
import hashlib
import json
import tempfile
from types import MappingProxyType
from uuid import uuid4

from access_policy import POLICY, Denied, authenticated
from domain_contracts import EDITIONS
from evals.golden_domains import CASES
from inference_broker import enabled as live_enabled
from resource_policy import Admission, FixtureCache
from tester_auth import TESTERS
from neon_auth import NEON
from signal_bus import Client

# Snapshot fixed inputs and controls as immutable values for this code deployment.
# There is deliberately no user-payload, provider, model or cache-key parameter.
_FIXTURES = json.dumps(CASES, sort_keys=True, allow_nan=False)
_VERSION = hashlib.sha256(_FIXTURES.encode()).hexdigest()
_EDITIONS = MappingProxyType({k: tuple(v) for k, v in EDITIONS.items()})


def _execute(edition, disabled, live):
    fixtures = json.loads(_FIXTURES)
    results, grades = {}, {}
    with tempfile.TemporaryDirectory(prefix="agents365-demo-") as root:
        client = Client(root, "public-demo", edition)
        try:
            for name in _EDITIONS[edition]:
                domain, kind, payload, _ = fixtures[name]
                if name == "executive-operations" and live:
                    payload = {**payload, "live": True}
                owner = client.domains[domain]
                if name in disabled:
                    owner.set_adapter(name + "@1", False, "demo-owner", "sandbox simulation")
                task = client.publish(domain, "fixture", str(uuid4()), kind, payload)
                owner.run_one()
                row = owner.get(task)
                results[name] = {"state": row["status"],
                                 "result": json.loads(row["output"]) if row["output"] else None,
                                 "error": row["error"]}
                grades[name] = json.loads(row["evaluation"]) if row["evaluation"] else None
        finally:
            client.close()
    return {"results": results, "grades": grades}


def _cacheable(bundle, names, disabled):
    # Never reuse infrastructure errors, rejected grades, or incomplete runs.
    if set(bundle["results"]) != set(names) or set(bundle["grades"]) != set(names):
        return False
    for name in names:
        row, grade = bundle["results"][name], bundle["grades"][name]
        if name in disabled:
            if row["state"] != "blocked" or row["result"] is not None or grade is not None:
                return False
        elif (row["state"] != "review" or row["error"] or row["result"] is None or
              not grade or grade.get("passed") is not True):
            return False
    return True


class DemoService:
    def __init__(self, admission=None, cache=None):
        self.admission = admission or Admission()
        self.cache = cache or FixtureCache()

    def run(self, edition, disabled, *, session, principal=None, live=False, request_id=None,
            tester_token=None, neon_token=None):
        if (not isinstance(edition, str) or edition not in _EDITIONS or
                type(live) is not bool or not isinstance(disabled, (list, tuple)) or
                len(disabled) > len(_EDITIONS[edition]) or
                any(not isinstance(n, str) or n not in _EDITIONS[edition] for n in disabled)):
            raise ValueError("Unknown demo controls")
        disabled = tuple(sorted(set(disabled)))
        subject = "oidc:" + hashlib.sha256(principal.subject.encode()).hexdigest() if authenticated(principal) else None
        if tester_token is not None:
            tester = TESTERS.identity(tester_token, session)
            if tester is None or live:
                raise Denied("Tester session cannot authorize this run")
            subject = "tester:" + tester
        if neon_token is not None:
            identity = NEON.identity(neon_token, session)
            if identity is None or live or tester_token is not None:
                raise Denied("Email session cannot authorize this run")
            subject = identity.subject
        if live and (subject is None or not live_enabled() or
                     "executive-operations" not in _EDITIONS[edition] or
                     "executive-operations" in disabled):
            raise Denied("Live demo is not authorized")
        # Admission precedes temp DBs, worker creation and consumption of a grant.
        # Cache hits are also rate/concurrency limited; logout/new sessions do not
        # clear global or verified-subject usage. No live result enters the cache.
        with self.admission.admit(session, subject):
            grant = POLICY.activate(principal, session, request_id) if live else nullcontext()
            with grant:
                if live:
                    return {**_execute(edition, disabled, True), "cached": False}
                bundle, cached = self.cache.get_or_compute(
                    (_VERSION, edition, disabled),
                    lambda: _execute(edition, disabled, False),
                    lambda value: _cacheable(value, _EDITIONS[edition], disabled))
                return {**bundle, "cached": cached}


# Imported once per application process, shared across Streamlit reruns/sessions.
DEMO = DemoService()
