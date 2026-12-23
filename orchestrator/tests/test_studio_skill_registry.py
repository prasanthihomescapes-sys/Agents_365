"""Versioned skill registry, two-step approval, digest binding, and rollback."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engineering_roles import normalize
from studio_eval_gate import COHORT_MODE
from studio_skill_registry import (
    DEFAULT_SKILLS, SKILL_IDS, SkillBlocked, SkillRegistry, active_skill, default_spec, spec_digest,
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
        with self.assertRaisesRegex(SkillBlocked, "Insufficient frozen training"):
            self.registry.propose(self.skill, {"notes": "dup"})

    def test_prequeued_holdout_is_not_prospective(self):
        self.accept_cases(5, "train")
        pre = self.accept_cases(3, "pre")
        candidate = self.registry.propose(self.skill, {"notes": "later"})
        with self.assertRaisesRegex(SkillBlocked, "Prospective holdout"):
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

    def test_streamlit_skill_registry_keeps_v1_defaults_visible(self):
        from streamlit.testing.v1 import AppTest
        with patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": str(self.root)}):
            app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
            app.radio(key="studio_workflow").set_value("Skill registry").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Versioned skill registry" in x.value for x in app.subheader))
        self.assertTrue(any("deterministic @1 default" in x.value for x in app.caption))
        self.assertTrue(any("requirements.prd-binding@1" in x.value for x in app.text))


if __name__ == "__main__":
    unittest.main()
