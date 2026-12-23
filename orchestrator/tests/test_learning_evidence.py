"""Adversarial tests for exact-content learning and prospective holdout."""
import tempfile
import unittest
from pathlib import Path
from core import Contract, Registry, Orchestrator

S = {"type": "object", "required": ["value"], "properties": {"value": {"type": "integer"}}, "additionalProperties": False}


class LearningEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.reg = Registry(revision="fixture-build")
        for name in ("alpha", "beta"):
            self.reg.register(Contract(name, "1", ("test",), S, S, "1", "exact"), lambda p: dict(p), lambda p, o: {"passed": p == o})
        self.o = Orchestrator(Path(tmp.name) / "learning.db", "test", self.reg, lambda k, c: "alpha@1")
        self.addCleanup(self.o.db.close)

    def submit(self, value, tag):
        return self.o.submit("test", {"value": value}, tag, occurrence=tag)

    def accept(self, t):
        self.assertEqual(self.o.run_one(), t)
        self.assertEqual(self.o.get(t)["status"], "review")
        self.o.review(t, True, "owner")
        return t

    def execute(self, i, tag=None):
        return self.accept(self.submit(i, tag or str(i)))

    def train(self):
        for i in range(5):
            t = self.execute(i)
        return t

    def test_occurrence_ids_do_not_create_distinct_content(self):
        for i in range(5):
            t = self.execute(42, str(i))
        with self.assertRaises(ValueError):
            self.o.propose(t)

    def test_prequeued_holdout_not_counted(self):
        t = self.train()
        pre = [self.submit(i, str(i)) for i in range(5, 8)]
        rule = self.o.propose(t)
        for tid in pre:
            self.accept(tid)
        with self.assertRaises(ValueError):
            self.o.promote(rule, "owner")
        for i in range(8, 11):
            self.execute(i)
        self.o.promote(rule, "owner")
        self.assertEqual(self.o.db.execute("SELECT count(*) FROM rule_evidence WHERE rule_id=?", (rule,)).fetchone()[0], 8)

    def test_duplicate_holdout_content_rejected(self):
        t = self.train()
        rule = self.o.propose(t)
        for i in (0, 5, 6):
            self.execute(i, "hold-" + str(i))
        with self.assertRaises(ValueError):
            self.o.promote(rule, "owner")

    def test_current_evidence_required_and_active_rule_revoked(self):
        t = self.train()
        rule = self.o.propose(t)
        for i in range(5, 8):
            self.execute(i)
        self.o.promote(rule, "owner")
        with self.assertRaises(Exception):
            self.o.db.execute("UPDATE rule_evidence SET content_hash='wrong'")
        with self.assertRaises(Exception):
            self.o.db.execute("UPDATE reviews SET accepted=0 WHERE task_id=?", (t,))
        self.o.db.execute("UPDATE tasks SET output=? WHERE id=?", ('{"value":999}', t))
        new = self.execute(9)
        self.assertEqual(self.o.get(new)["mode"], "inference")
        self.assertEqual(self.o.db.execute("SELECT status FROM rules WHERE id=?", (rule,)).fetchone()[0], "revoked")

    def test_other_candidate_generation_invalidates_old_training(self):
        t = self.train()
        rule = self.o.propose(t)
        self.o.set_adapter("beta@1", False, "owner", "test")
        self.o.set_adapter("beta@1", True, "owner", "test")
        for i in range(5, 8):
            self.execute(i)
        with self.assertRaises(ValueError):
            self.o.promote(rule, "owner")

    def test_valid_promoted_route_and_owner_revoke(self):
        rule = self.o.propose(self.train())
        for i in range(5, 8):
            self.execute(i)
        self.o.promote(rule, "owner")
        t = self.execute(8)
        self.assertEqual(self.o.get(t)["mode"], "rule")
        self.o.revoke(rule, "owner")
        t = self.execute(9)
        self.assertEqual(self.o.get(t)["mode"], "inference")

    def test_legacy_rule_without_cohort_is_unusable(self):
        rule = self.o.propose(self.train())
        for i in range(5, 8):
            self.execute(i)
        self.o.promote(rule, "owner")
        self.o.db.execute("DROP TRIGGER cohort_no_delete")
        self.o.db.execute("DELETE FROM rule_cohorts WHERE rule_id=?", (rule,))
        t = self.execute(8)
        self.assertEqual(self.o.get(t)["mode"], "inference")
        self.assertEqual(self.o.db.execute("SELECT status FROM rules WHERE id=?", (rule,)).fetchone()[0], "revoked")


if __name__ == "__main__":
    unittest.main()
