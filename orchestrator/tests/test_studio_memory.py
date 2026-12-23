import unittest

from core import fingerprint
from studio_memory import (
    KNOWLEDGE_MAX_SECONDS, MEMORY_VERSION, AttemptIdentity, AttemptScratch, MemoryBlocked,
    approved_knowledge,
)


class ScratchTests(unittest.TestCase):
    identity = AttemptIdentity("1" * 64, "2" * 64)
    snapshot = "3" * 64

    def scratch(self):
        return AttemptScratch(self.identity, self.snapshot, 120, now=100)

    def test_only_exact_attempt_consumes_reference_once(self):
        scratch = self.scratch()
        for identity in (AttemptIdentity("4" * 64, self.identity.capsule_sha256),
                         AttemptIdentity(self.identity.request_id, "4" * 64)):
            with self.assertRaisesRegex(MemoryBlocked, "scratch_scope_mismatch"):
                scratch.take(identity, now=101)
        self.assertEqual(scratch.take(self.identity, now=101), self.snapshot)
        with self.assertRaisesRegex(MemoryBlocked, "scratch_unavailable"):
            scratch.take(self.identity, now=101)

    def test_scratch_expires_at_deadline_and_cannot_reopen(self):
        scratch = self.scratch()
        with self.assertRaisesRegex(MemoryBlocked, "scratch_expired"):
            scratch.take(self.identity, now=120)
        with self.assertRaisesRegex(MemoryBlocked, "scratch_unavailable"):
            scratch.take(self.identity, now=101)

    def test_clock_rollback_is_not_a_way_to_read_scratch(self):
        with self.assertRaisesRegex(MemoryBlocked, "scratch_expired"):
            self.scratch().take(self.identity, now=99)

    def test_explicit_close_is_repeatable_and_destroys_reference(self):
        scratch = self.scratch()
        scratch.close()
        scratch.close()
        self.assertIsNone(scratch._snapshot)
        with self.assertRaisesRegex(MemoryBlocked, "scratch_unavailable"):
            scratch.take(self.identity, now=101)

    def test_missing_snapshot_is_reported_by_name(self):
        with self.assertRaisesRegex(MemoryBlocked, "missing_memory_evidence") as error:
            AttemptScratch(self.identity, None, 120, now=100)
        self.assertEqual(error.exception.missing_evidence, ("snapshot_sha256",))

    def test_overlong_scratch_window_is_rejected(self):
        with self.assertRaisesRegex(MemoryBlocked, "scratch_expired"):
            AttemptScratch(self.identity, self.snapshot, 3701, now=100)


class ApprovedKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "version": MEMORY_VERSION, "scope_sha256": "1" * 64, "evidence_sha256": "2" * 64,
            "precedent_sha256": "3" * 64, "issued_at": 100, "expires_at": 120,
        }
        self.pin = fingerprint(self.record)

    def resolve(self, **changes):
        params = {"record": self.record, "trusted_owner_digest": self.pin, "scope_sha256": "1" * 64,
                  "verified_evidence_sha256": "2" * 64, "now": 101}
        return approved_knowledge(**{**params, **changes})

    def test_scoped_pinned_reference_is_advisory_not_authority(self):
        result = self.resolve()
        self.assertEqual(result["usage"], "advisory_reference_only")
        self.assertEqual(result["record_sha256"], self.pin)
        self.assertFalse(result["authorized"])
        self.assertFalse(result["release_authorized"])
        self.assertNotIn("evidence_sha256", result)

    def test_missing_approval_and_missing_record_are_declared(self):
        for changes, code, names in (
            ({"trusted_owner_digest": None, "verified_evidence_sha256": None}, "missing_memory_evidence",
             ("trusted_owner_digest", "verified_evidence_sha256")),
            ({"record": None}, "missing_approved_knowledge", ("owner_approved_record",)),
        ):
            with self.assertRaisesRegex(MemoryBlocked, code) as error:
                self.resolve(**changes)
            self.assertEqual(error.exception.missing_evidence, names)

    def test_modified_record_does_not_match_owner_pin(self):
        changed = {**self.record, "precedent_sha256": "4" * 64}
        with self.assertRaisesRegex(MemoryBlocked, "unverified_owner_approval"):
            self.resolve(record=changed)

    def test_bound_scope_and_evidence_are_required(self):
        for field in ("scope_sha256", "verified_evidence_sha256"):
            with self.assertRaisesRegex(MemoryBlocked, "knowledge_scope_or_evidence_mismatch"):
                self.resolve(**{field: "4" * 64})

    def test_future_expired_and_overlong_knowledge_fail_closed(self):
        for now in (99, 120):
            with self.assertRaisesRegex(MemoryBlocked, "knowledge_outside_reuse_window"):
                self.resolve(now=now)
        overlong = {**self.record, "expires_at": 101 + KNOWLEDGE_MAX_SECONDS}
        with self.assertRaisesRegex(MemoryBlocked, "knowledge_outside_reuse_window"):
            self.resolve(record=overlong, trusted_owner_digest=fingerprint(overlong))

    def test_free_text_is_not_read_into_reusable_knowledge(self):
        raw = {**self.record, "content": "RAW-DO-NOT-COPY"}
        with self.assertRaisesRegex(MemoryBlocked, "invalid_knowledge_record"):
            self.resolve(record=raw, trusted_owner_digest=fingerprint(raw))


if __name__ == "__main__":
    unittest.main()
