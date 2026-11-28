import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from resource_policy import Admission, FixtureCache, Limits, ResourceBusy


class AdmissionTests(unittest.TestCase):
    def test_concurrent_burst_is_bounded_without_queue(self):
        gate = Admission()
        start = threading.Barrier(16)
        attempted = threading.Barrier(16)

        def attempt(i):
            start.wait(timeout=10)
            try:
                with gate.admit(str(i)):
                    attempted.wait(timeout=10)
                    return True
            except ResourceBusy:
                attempted.wait(timeout=10)
                return False

        with ThreadPoolExecutor(max_workers=16) as pool:
            accepted = list(pool.map(attempt, range(16)))
        self.assertEqual(sum(accepted), 2)
        with gate.admit("next"):
            pass

    def test_session_and_subject_concurrency_across_sessions(self):
        gate = Admission()
        with gate.admit("a", "alice"):
            for session, subject in (("a", None), ("b", "alice")):
                with self.assertRaises(ResourceBusy):
                    with gate.admit(session, subject):
                        self.fail("overlapping identity admitted")
            with gate.admit("c", "bob"):
                pass

    def test_rate_windows_and_global_limit_survive_session_rotation(self):
        now = [100.0]
        gate = Admission(Limits(requests=3, session_requests=2), clock=lambda: now[0])
        for _ in range(2):
            with gate.admit("a"):
                pass
        with self.assertRaises(ResourceBusy) as exc:
            with gate.admit("a"):
                pass
        self.assertEqual(exc.exception.retry_after, 60)
        with gate.admit("b"):
            pass
        with self.assertRaises(ResourceBusy):
            with gate.admit("new-session"):
                pass
        now[0] = 160.0
        with gate.admit("a"):
            pass

    def test_verified_subject_rate_spans_new_sessions(self):
        gate = Admission(Limits(subject_requests=2))
        for i in range(2):
            with gate.admit(str(i), "alice"):
                pass
        with self.assertRaises(ResourceBusy):
            with gate.admit("new", "alice"):
                pass
        with gate.admit("new", "bob"):
            pass

    def test_identity_storage_bounded_and_no_active_eviction(self):
        now = [100.0]
        gate = Admission(Limits(tracked_identities=1), clock=lambda: now[0])
        with gate.admit("active"):
            now[0] = 200.0
            with self.assertRaises(ResourceBusy):
                with gate.admit("new"):
                    pass
        with gate.admit("new"):
            pass
        self.assertEqual(len(gate._identities), 1)
        self.assertNotIn("new", gate._identities)

    def test_partial_capacity_denial_does_not_charge_or_leak(self):
        gate = Admission(Limits(tracked_identities=1, requests=1))
        with self.assertRaises(ResourceBusy):
            with gate.admit("a", "alice"):
                pass
        with gate.admit("b"):
            pass

    def test_failure_and_cancellation_release_slots_but_charge_rate(self):
        gate = Admission(Limits(concurrent=1, session_requests=2))
        for failure in (RuntimeError, KeyboardInterrupt):
            with self.assertRaises(failure):
                with gate.admit("a"):
                    raise failure()
        with gate.admit("b"):
            pass
        with self.assertRaises(ResourceBusy):
            with gate.admit("a"):
                pass

    def test_invalid_limits_and_unbounded_identities(self):
        for value in (0, -1, True, 1.5, 100000):
            with self.assertRaises(ValueError):
                Limits(requests=value)
        gate = Admission()
        for session in (None, "", "x" * 256):
            with self.assertRaises(ValueError):
                with gate.admit(session):
                    pass


class CacheTests(unittest.TestCase):
    def test_mutable_results_are_never_shared(self):
        cache = FixtureCache()
        original = {"items": [1]}
        first, hit = cache.get_or_compute("a", lambda: original, lambda _: True)
        self.assertFalse(hit)
        original["items"].append(2)
        first["items"].append(3)
        second, hit = cache.get_or_compute("a", lambda: self.fail("cache miss"), lambda _: True)
        self.assertTrue(hit)
        self.assertEqual(second, {"items": [1]})
        second["items"].clear()
        self.assertEqual(cache.get_or_compute("a", lambda: None, lambda _: True)[0], {"items": [1]})

    def test_entry_count_lru_and_total_byte_bounds(self):
        cache = FixtureCache(max_entries=2, max_bytes=16, entry_bytes=10)
        for key in ("a", "b", "a", "c"):
            cache.get_or_compute(key, lambda: "1234", lambda _: True)
        self.assertEqual(list(cache._entries), ["a", "c"])
        self.assertLessEqual(cache._bytes, 16)
        cache.get_or_compute("d", lambda: "12345678", lambda _: True)
        self.assertLessEqual(cache._bytes, 16)
        self.assertLessEqual(len(cache._entries), 2)

    def test_oversize_failed_and_nonfinite_results_not_cached(self):
        cache = FixtureCache(entry_bytes=10)
        for key, value, cacheable in (("large", "x" * 50, True), ("bad", {}, False)):
            for _ in range(2):
                _, hit = cache.get_or_compute(key, lambda: value, lambda _: cacheable)
                self.assertFalse(hit)
        with self.assertRaises(ValueError):
            cache.get_or_compute("nan", lambda: float("nan"), lambda _: True)
        self.assertFalse(cache._entries)
        self.assertFalse(cache._filling)

    def test_same_key_fill_and_total_fills_are_bounded(self):
        cache = FixtureCache(max_fills=1)
        started, release = threading.Event(), threading.Event()

        def compute():
            started.set()
            if not release.wait(timeout=10):
                raise RuntimeError("test timeout")
            return {"ok": True}

        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(cache.get_or_compute, "a", compute, lambda _: True)
            self.assertTrue(started.wait(timeout=10))
            try:
                for key in ("a", "b"):
                    with self.assertRaises(ResourceBusy):
                        cache.get_or_compute(key, lambda: self.fail("extra fill"), lambda _: True)
            finally:
                release.set()
            self.assertFalse(task.result(timeout=10)[1])
        self.assertTrue(cache.get_or_compute("a", compute, lambda _: True)[1])

    def test_failed_fill_releases_key(self):
        cache = FixtureCache()
        def fail():
            raise RuntimeError("synthetic failure")
        with self.assertRaises(RuntimeError):
            cache.get_or_compute("a", fail, lambda _: True)
        self.assertEqual(cache.get_or_compute("a", lambda: 42, lambda _: True), (42, False))
