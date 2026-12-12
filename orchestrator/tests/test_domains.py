import json
import tempfile
import unittest

from auth import (
    DomainVerifier,
    OWNER_SCOPES,
    SCOPE_PUBLISH,
    SCOPE_REVIEW,
    generate_db_key,
    generate_domain_keypair,
    mint_token,
)
from domain_contracts import SPECS
from evals.golden_domains import CASES
from evals.meeting import GOLDEN_ITEMS, FIELDS
from signal_bus import Client


class DomainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clients = {}
        self.conn_tokens = {}
        self.owners = {}
        for domain in ("personal", "business"):
            kid = f"{domain}-k1"
            priv, pub, _, _ = generate_domain_keypair(kid)
            verifier = DomainVerifier("golden", domain, {kid: pub})
            kinds = [k for d, k, _, _ in SPECS.values() if d == domain]
            self.clients[domain] = Client(self.tmp.name, "golden", "enterprise", domain,
                                          verifier=verifier, db_key=generate_db_key())
            self.conn_tokens[domain] = mint_token(
                priv, key_id=kid, client="golden", domain=domain,
                role="connector", subject="fixture", scopes=(SCOPE_PUBLISH,), kinds=kinds,
            )
            owner_tok = mint_token(
                priv, key_id=kid, client="golden", domain=domain,
                role="owner", subject="owner", scopes=OWNER_SCOPES,
            )
            self.owners[domain] = verifier.verify(owner_tok, required_scope=SCOPE_REVIEW)

    def tearDown(self):
        for c in self.clients.values():
            c.close()
        self.tmp.cleanup()

    def test_six_golden_transactions(self):
        for name, (domain, kind, payload, expected) in CASES.items():
            with self.subTest(name=name):
                c = self.clients[domain]
                t = c.publish(self.conn_tokens[domain], name, kind, payload)
                o = c.orchestrator
                self.assertEqual(o.run_one(), t)
                task = o.get(t)
                self.assertEqual(task["status"], "review", task["error"])
                actual = json.loads(task["output"])
                if expected is None:
                    self.assertCountEqual([tuple(i[k] for k in FIELDS) for i in actual["meeting"]["accepted"]], GOLDEN_ITEMS)
                    self.assertEqual(actual["brief"]["commitments"], 3)
                    self.assertEqual(actual["brief"]["drafts"], 3)
                else:
                    self.assertEqual(actual, expected)

    def test_domain_boundary_and_occurrence(self):
        d, k, p, _ = CASES["personal-finance"]
        with self.assertRaises(ValueError):
            self.clients["business"].publish(self.conn_tokens["business"], "x", k, p)
        with self.assertRaises(ValueError):
            self.clients["business"].publish(self.conn_tokens["personal"], "x", k, p)
        c = self.clients[d]
        tok = self.conn_tokens[d]
        a = c.publish(tok, "day1", k, p)
        self.assertEqual(a, c.publish(tok, "day1", k, p))
        self.assertNotEqual(a, c.publish(tok, "day2", k, p))
        with self.assertRaises(ValueError):
            c.publish(tok, "day1", k, {**p, "budget_minor": 1})

    def test_kill_isolation_and_stale_generation(self):
        d, k, p, _ = CASES["personal-finance"]
        c = self.clients[d]
        o = c.orchestrator
        tok = self.conn_tokens[d]
        owner = self.owners[d]
        a = c.publish(tok, "a", k, p)
        o.run_one()
        o.set_adapter("personal-finance@1", False, owner, "test")
        o.set_adapter("personal-finance@1", True, owner, "test")
        with self.assertRaises(ValueError):
            o.review(a, True, owner)
        o.set_adapter("personal-finance@1", False, owner, "test")
        b = c.publish(tok, "b", k, p)
        o.run_one()
        self.assertEqual(o.get(b)["status"], "blocked")
        d, k, p, _ = CASES["life-management"]
        t = c.publish(tok, "c", k, p)
        o.run_one()
        self.assertEqual(o.get(t)["status"], "review")

    def test_edition(self):
        with tempfile.TemporaryDirectory() as root:
            _, pub_p, _, _ = generate_domain_keypair("p1")
            _, pub_b, _, _ = generate_domain_keypair("b1")
            vp = DomainVerifier("p", "personal", {"p1": pub_p})
            vb = DomainVerifier("p", "business", {"b1": pub_b})
            c = Client(root, "p", "personal", "personal", verifier=vp, db_key=generate_db_key())
            try:
                self.assertEqual(c.domain, "personal")
                with self.assertRaises(ValueError):
                    Client(root, "p", "personal", "business", verifier=vb, db_key=generate_db_key())
            finally:
                c.close()
