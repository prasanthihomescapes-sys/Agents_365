"""Versioned skill registry, two-step approval, digest binding, and rollback."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from engineering_roles import normalize
from studio_eval_gate import COHORT_MODE
from studio_skill_registry import (
    DEFAULT_SKILLS, SKILL_IDS, WINDOW, SkillBlocked, SkillRegistry, active_skill, default_spec, spec_digest,
)

ROOT = Path(__file__).resolve().parents[2]


def brief(label):
    return normalize(label, "Maintenance", f"Evaluate skill evidence for {label}.", f"{label} stays distinct")


class SkillRegistryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.registry = SkillRegistry(self.root / "skill-registry.sqlite")
        self.addCleanup(self.registry.close)
        self.skill = DEFAULT_SKILLS["requirements"]

    def accept_cases(self, count, prefix, skill=None):
        skill = skill or self.skill
        ids = []
        for i in range(count):
            case_id = self.registry.submit_case(skill, {"request": brief(f"{prefix}-{i}"), "n": i, "prefix": prefix})
            self.registry.review_case(case_id, True, "owner")
            ids.append(case_id)
        return ids

    def propose(self):
        self.accept_cases(5, "train")
        return self.registry.propose(self.skill, {"notes": "candidate revision"})

    def qualify(self):
        candidate = self.propose()
        self.accept_cases(3, "hold")
        evaluation = self.registry.evaluate(candidate["digest"])
        self.assertEqual(evaluation["status"], "qualified_evidence_only")
        self.assertEqual(evaluation["mode"], COHORT_MODE)
        return candidate, evaluation

    def test_seeds_fifteen_deterministic_v1_defaults(self):
        skills = self.registry.list_skills()
        self.assertEqual(len(skills), 15)
        self.assertEqual(tuple(row["skill_id"] for row in skills), SKILL_IDS)
        for row in skills:
            self.assertEqual(row["active"]["version"], 1)
            self.assertEqual(row["active"]["status"], "active")
            self.assertEqual(row["active"]["identity"], f"{row['skill_id']}@1")
            self.assertEqual(row["active"]["digest"], spec_digest(default_spec(row["skill_id"], 1)))
            self.assertIsNone(row["candidate"])

    def test_active_skill_defaults_without_registry_file(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGENTS365_STUDIO_SKILL_REGISTRY", None)
            os.environ.pop("AGENTS365_STUDIO_HOME", None)
            self.assertEqual(active_skill("requirements.prd-binding@1"), "requirements.prd-binding@1")

    def test_duplicate_content_does_not_create_training_diversity(self):
        payload = {"request": brief("same"), "n": 1}
        for _ in range(5):
            case_id = self.registry.submit_case(self.skill, payload)
            if self.registry.db.execute("SELECT reviewed FROM skill_cases WHERE id=?", (case_id,)).fetchone()[0] is None:
                self.registry.review_case(case_id, True, "owner")
        with self.assertRaisesRegex(SkillBlocked, "Insufficient training cases"):
            self.registry.propose(self.skill, {"notes": "dup"})

    def test_prequeued_holdout_is_not_prospective(self):
        self.accept_cases(5, "train")
        pre = self.accept_cases(3, "pre")
        candidate = self.registry.propose(self.skill, {"notes": "later"})
        with self.assertRaisesRegex(SkillBlocked, "prospective holdout"):
            self.registry.evaluate(candidate["digest"])
        self.accept_cases(3, "after")
        evaluation = self.registry.evaluate(candidate["digest"])
        self.assertEqual(evaluation["status"], "qualified_evidence_only")
        self.assertEqual(len(pre), 3)

    def test_two_step_approval_digest_binding_promotion_and_rollback(self):
        candidate, evaluation = self.qualify()
        with self.assertRaises(SkillBlocked):
            self.registry.investigate("0" * 64, "alice")
        self.registry.investigate(candidate["digest"], "alice")
        with self.assertRaisesRegex(SkillBlocked, "distinct human"):
            self.registry.promote(candidate["digest"], "alice")
        with self.assertRaises(SkillBlocked):
            self.registry.promote("0" * 64, "bob")
        promoted = self.registry.promote(candidate["digest"], "bob")
        self.assertEqual(promoted["identity"], f"{self.skill}@2")
        self.assertEqual(promoted["status"], "active")
        self.assertEqual(self.registry.version(self.skill, 1)["status"], "superseded")
        self.assertTrue(self.registry.reverify_active(self.skill))
        with patch.dict(os.environ, {"AGENTS365_STUDIO_SKILL_REGISTRY": str(self.registry.path)}):
            self.assertEqual(active_skill(f"{self.skill}@1"), f"{self.skill}@2")
        restored = self.registry.rollback(self.skill, "carol")
        self.assertEqual(restored["identity"], f"{self.skill}@1")
        self.assertEqual(self.registry.version(self.skill, 2)["status"], "rolled_back")
        self.assertEqual(evaluation["candidate_sha256"], candidate["digest"])

    def test_investigation_cannot_promote_and_reviews_are_immutable(self):
        candidate, _ = self.qualify()
        self.registry.investigate(candidate["digest"], "alice")
        with self.assertRaises(Exception):
            self.registry.db.execute("UPDATE skill_approvals SET reviewer='mallory'")
        with self.assertRaises(Exception):
            self.registry.db.execute("UPDATE skill_evidence SET content_hash='00'")
        case_id = self.registry.db.execute("SELECT id FROM skill_cases LIMIT 1").fetchone()[0]
        with self.assertRaises(Exception):
            self.registry.review_case(case_id, False, "owner")
        self.assertEqual(self.registry.active(self.skill)["version"], 1)

    def test_stale_active_skill_fails_reverification_after_tamper(self):
        candidate, _ = self.qualify()
        self.registry.investigate(candidate["digest"], "alice")
        self.registry.promote(candidate["digest"], "bob")
        case_id = self.registry.db.execute(
            "SELECT case_id FROM skill_evidence WHERE digest=? AND stage='train' LIMIT 1",
            (candidate["digest"],)).fetchone()[0]
        self.registry.db.execute("DROP TRIGGER skill_case_review_immutable")
        self.registry.db.execute("UPDATE skill_cases SET accepted=0 WHERE id=?", (case_id,))
        self.assertFalse(self.registry.reverify_active(self.skill))
        with patch.dict(os.environ, {"AGENTS365_STUDIO_SKILL_REGISTRY": str(self.registry.path)}):
            self.assertEqual(active_skill(f"{self.skill}@1"), f"{self.skill}@1")

    def test_streamlit_skill_registry_keeps_v1_defaults_visible(self):
        from streamlit.testing.v1 import AppTest
        with patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": str(self.root)}):
            app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
            app.radio(key="studio_workflow").set_value("Skill registry").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Versioned skill registry" in x.value for x in app.subheader))
        self.assertTrue(any("deterministic @1 default" in x.value for x in app.caption))
        self.assertTrue(any("requirements.prd-binding@1" in x.value for x in app.text))
        self.assertTrue((self.root / "skill-registry.sqlite").is_file())

    def test_durable_promotion_survives_a_fresh_store_handle(self):
        home = self.root / "durable-home"
        home.mkdir()
        path = home / "skill-registry.sqlite"
        with patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": str(home)}):
            first = SkillRegistry(path)
            try:
                for i in range(5):
                    case_id = first.submit_case(self.skill, {"request": brief(f"ui-train-{i}"), "n": i})
                    first.review_case(case_id, True, "owner")
                candidate = first.propose(self.skill, {"notes": "durable"})
                for i in range(3):
                    case_id = first.submit_case(self.skill, {"request": brief(f"ui-hold-{i}"), "n": i})
                    first.review_case(case_id, True, "owner")
                first.evaluate(candidate["digest"])
                first.investigate(candidate["digest"], "alice")
                first.promote(candidate["digest"], "bob")
            finally:
                first.close()
            self.assertEqual(active_skill(f"{self.skill}@1"), f"{self.skill}@2")
            second = SkillRegistry(path)
            try:
                self.assertEqual(second.active(self.skill)["identity"], f"{self.skill}@2")
            finally:
                second.close()
            from streamlit.testing.v1 import AppTest
            app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
            app.radio(key="studio_workflow").set_value("Skill registry").run()
            self.assertFalse(app.exception)
            self.assertTrue(any(f"{self.skill}@2" in x.value for x in app.text))

    def test_rejected_and_pending_holdouts_block_evaluation(self):
        candidate = self.propose()
        rejected = self.registry.submit_case(self.skill, {"request": brief("hold-rejected"), "n": 1})
        self.registry.review_case(rejected, False, "owner")
        for i in range(3):
            case_id = self.registry.submit_case(self.skill, {"request": brief(f"hold-ok-{i}"), "n": i})
            self.registry.review_case(case_id, True, "owner")
        with self.assertRaisesRegex(SkillBlocked, "rejected"):
            self.registry.evaluate(candidate["digest"])
        pending_candidate_skill = DEFAULT_SKILLS["delivery"]
        self.accept_cases(5, "delivery-train", skill=pending_candidate_skill)
        pending_candidate = self.registry.propose(pending_candidate_skill, {"notes": "pending"})
        self.registry.submit_case(pending_candidate_skill, {"request": brief("hold-pending"), "n": 9})
        for i in range(3):
            case_id = self.registry.submit_case(pending_candidate_skill, {"request": brief(f"delivery-hold-{i}"), "n": i})
            self.registry.review_case(case_id, True, "owner")
        with self.assertRaisesRegex(SkillBlocked, "unreviewed"):
            self.registry.evaluate(pending_candidate["digest"])

    def test_rejected_and_pending_training_block_proposal(self):
        self.accept_cases(5, "train")
        rejected = self.registry.submit_case(self.skill, {"request": brief("train-rejected"), "n": 99})
        self.registry.review_case(rejected, False, "owner")
        with self.assertRaisesRegex(SkillBlocked, "rejected"):
            self.registry.propose(self.skill, {"notes": "blocked"})
        other = DEFAULT_SKILLS["architecture"]
        self.accept_cases(5, "arch-train", skill=other)
        self.registry.submit_case(other, {"request": brief("arch-pending"), "n": 3})
        with self.assertRaisesRegex(SkillBlocked, "unreviewed"):
            self.registry.propose(other, {"notes": "blocked"})

    def test_rollback_then_upgrade_allocates_the_next_unused_version(self):
        candidate, _ = self.qualify()
        self.registry.investigate(candidate["digest"], "alice")
        self.registry.promote(candidate["digest"], "bob")
        self.registry.rollback(self.skill, "carol")
        self.accept_cases(5, "train-again")
        nxt = self.registry.propose(self.skill, {"notes": "after rollback"})
        self.assertEqual(nxt["version"], 3)
        self.assertEqual(nxt["identity"], f"{self.skill}@3")
        self.assertEqual(nxt["supersedes"], 1)

    def test_failed_expired_and_withdrawn_candidates_can_be_replaced(self):
        candidate = self.propose()
        self.accept_cases(3, "hold")
        evaluation = self.registry.evaluate(candidate["digest"])
        self.assertEqual(evaluation["status"], "qualified_evidence_only")
        self.registry.close_candidate(candidate["digest"], "owner", "withdrawn")
        self.assertIsNone(self.registry.candidate(self.skill))
        self.accept_cases(5, "train-replace")
        replacement = self.registry.propose(self.skill, {"notes": "replacement"})
        self.assertEqual(replacement["version"], 3)
        self.registry.close_candidate(replacement["digest"], "owner", "rejected")
        self.accept_cases(5, "train-expire")
        expired = self.registry.propose(self.skill, {"notes": "expire-me"})
        self.registry.close_candidate(expired["digest"], "owner", "expired")
        self.accept_cases(5, "train-after-expire")
        again = self.registry.propose(self.skill, {"notes": "after expire"})
        self.assertEqual(again["status"], "candidate")

    def test_rollback_closes_an_open_candidate(self):
        candidate, _ = self.qualify()
        self.registry.investigate(candidate["digest"], "alice")
        self.registry.promote(candidate["digest"], "bob")
        self.accept_cases(5, "more-train")
        open_candidate = self.registry.propose(self.skill, {"notes": "open during rollback"})
        self.registry.rollback(self.skill, "carol")
        self.assertEqual(self.registry.by_digest(open_candidate["digest"])["status"], "withdrawn")
        self.assertEqual(self.registry.active(self.skill)["version"], 1)

    def test_oversized_training_cohort_is_rejected_before_insert(self):
        self.accept_cases(65, "too-many")
        with self.assertRaisesRegex(SkillBlocked, "cohort size"):
            self.registry.propose(self.skill, {"notes": "too big"})
        self.assertIsNone(self.registry.candidate(self.skill))

    def test_tampered_active_skill_is_not_reused_by_active_skill(self):
        candidate, _ = self.qualify()
        self.registry.investigate(candidate["digest"], "alice")
        self.registry.promote(candidate["digest"], "bob")
        case_id = self.registry.db.execute(
            "SELECT case_id FROM skill_evidence WHERE digest=? AND stage='train' LIMIT 1",
            (candidate["digest"],)).fetchone()[0]
        self.registry.db.execute("DROP TRIGGER skill_case_review_immutable")
        self.registry.db.execute("UPDATE skill_cases SET accepted=0 WHERE id=?", (case_id,))
        self.assertFalse(self.registry.reverify_active(self.skill))
        with patch.dict(os.environ, {"AGENTS365_STUDIO_SKILL_REGISTRY": str(self.registry.path)}):
            self.assertEqual(active_skill(f"{self.skill}@1"), f"{self.skill}@1")

    def test_promotion_without_investigation_is_rejected(self):
        candidate, _ = self.qualify()
        with self.assertRaisesRegex(SkillBlocked, "Investigation approval"):
            self.registry.promote(candidate["digest"], "bob")

    def test_rejected_case_recovers_after_new_training_window(self):
        self.accept_cases(5, "train")
        rejected = self.registry.submit_case(self.skill, {"request": brief("train-rejected"), "n": 99})
        self.registry.review_case(rejected, False, "owner")
        with self.assertRaisesRegex(SkillBlocked, "rejected"):
            self.registry.propose(self.skill, {"notes": "blocked"})
        with self.assertRaisesRegex(SkillBlocked, "Owner training-window reset"):
            self.registry.reset_training_window(self.skill, "")
        floor = self.registry.reset_training_window(self.skill, "owner")
        self.assertEqual(floor, rejected)
        self.assertEqual(self.registry.training_floor(self.skill), rejected)
        receipts = [row for row in self.registry.receipts(10) if row["event"] == "training_window_advanced"]
        self.assertTrue(receipts)
        self.assertIn("owner_reset", receipts[0]["details"])
        with self.assertRaisesRegex(SkillBlocked, "empty"):
            self.registry.propose(self.skill, {"notes": "no new cases"})
        self.accept_cases(5, "fresh-train")
        sneaky = self.registry.submit_case(self.skill, {"request": brief("fresh-rejected"), "n": 100})
        self.registry.review_case(sneaky, False, "owner")
        with self.assertRaisesRegex(SkillBlocked, "rejected"):
            self.registry.propose(self.skill, {"notes": "still blocked"})
        self.registry.reset_training_window(self.skill, "owner")
        self.accept_cases(5, "clean-train")
        candidate = self.registry.propose(self.skill, {"notes": "recovered"})
        self.assertEqual(candidate["status"], "candidate")
        stored = self.registry.db.execute(
            "SELECT accepted, reviewed FROM skill_cases WHERE id=?", (rejected,)).fetchone()
        self.assertEqual(stored["accepted"], 0)
        self.assertIsNotNone(stored["reviewed"])

    def test_rejected_holdout_recovers_after_candidate_close(self):
        candidate = self.propose()
        rejected = self.registry.submit_case(self.skill, {"request": brief("hold-rejected"), "n": 1})
        self.registry.review_case(rejected, False, "owner")
        self.accept_cases(3, "hold")
        with self.assertRaisesRegex(SkillBlocked, "rejected"):
            self.registry.evaluate(candidate["digest"])
        self.registry.close_candidate(candidate["digest"], "owner", "withdrawn")
        self.accept_cases(5, "after-close")
        replacement = self.registry.propose(self.skill, {"notes": "after rejected holdout"})
        self.assertEqual(replacement["status"], "candidate")
        stored = self.registry.db.execute(
            "SELECT accepted FROM skill_cases WHERE id=?", (rejected,)).fetchone()
        self.assertEqual(stored["accepted"], 0)

    def test_proposal_succeeds_after_more_than_max_lifetime_cases(self):
        self.accept_cases(65, "lifetime")
        with self.assertRaisesRegex(SkillBlocked, "cohort size"):
            self.registry.propose(self.skill, {"notes": "too big"})
        self.registry.reset_training_window(self.skill, "owner")
        self.accept_cases(5, "next-cohort")
        candidate = self.registry.propose(self.skill, {"notes": "after lifetime cap"})
        self.assertEqual(candidate["status"], "candidate")
        lifetime = self.registry.db.execute(
            "SELECT count(*) FROM skill_cases WHERE skill_id=?", (self.skill,)).fetchone()[0]
        self.assertGreater(lifetime, 64)

    def test_open_candidate_blocks_training_window_reset(self):
        self.propose()
        with self.assertRaisesRegex(SkillBlocked, "open candidate"):
            self.registry.reset_training_window(self.skill, "owner")

    def test_stale_candidate_auto_expires_and_allows_a_new_proposal(self):
        candidate = self.propose()
        stale_digest = candidate["digest"]
        future = time.time() + WINDOW + 10
        with patch("studio_skill_registry.time.time", return_value=future):
            with self.assertRaisesRegex(SkillBlocked, "expired"):
                self.registry.propose(self.skill, {"notes": "too soon after expiry"})
            expired = self.registry.by_digest(stale_digest)
            self.assertEqual(expired["status"], "expired")
            self.assertIsNone(self.registry.candidate(self.skill))
            receipts = [row for row in self.registry.receipts(10) if row["event"] == "candidate_closed"]
            self.assertTrue(receipts)
            self.assertIn("expired", receipts[0]["details"])
            self.accept_cases(5, "after-auto-expire")
            replacement = self.registry.propose(self.skill, {"notes": "after auto expire"})
        self.assertEqual(replacement["status"], "candidate")
        self.assertEqual(replacement["version"], 3)
        self.assertEqual(self.registry.by_digest(stale_digest)["status"], "expired")


if __name__ == "__main__":
    unittest.main()
