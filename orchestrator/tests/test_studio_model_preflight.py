import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_builder_handoff import bounded_git, prepare_builder
from studio_model_preflight import VERSION, PreflightBlocked, check
from studio_work_order import draft


class ModelPreflightTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        self.repo = root / "source"
        self.repo.mkdir()
        bounded_git(self.repo, "init", "--quiet")
        bounded_git(self.repo, "remote", "add", "origin",
                    "https://github.com/prasanthihomescapes-sys/Agents_365.git")
        bounded_git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "--allow-empty", "-qm", "base")
        paths = ["orchestrator/probe.py"]
        request = normalize("Budget test", "New feature", "Draft a non-sensitive patch.", "Return a bounded diff.")
        self.packet = run_studio(root / "ledger", request)
        self.scope = draft(self.repo, self.packet, fingerprint(self.packet), paths, ttl=600)
        self.child = prepare_builder(self.repo, self.packet, self.scope["work_order"],
                                     self.scope["work_order_sha256"], paths)
        self.now = self.scope["work_order"]["created_at"]
        self.request = b'{"synthetic":"not sent"}'
        self.quote = {
            "version": VERSION, "gateway": "sandbox", "model": "synthetic/fixture", "provider": "fixture",
            "request_sha256": hashlib.sha256(self.request).hexdigest(), "input_tokens_upper_bound": 11,
            "output_tokens_max": 21, "input_rate_usd_micros_per_million": 1_100_000,
            "output_rate_usd_micros_per_million": 2_200_000, "other_fees_upper_usd_micros": 10,
            "pricing_evidence_sha256": "0" * 64, "quoted_at": self.now, "expires_at": self.now + 70,
        }

    def preflight(self, *, changes=None, approval_patch=None, supplied=None, approval_digest=None):
        quote = {**self.quote, **(changes or {})}
        approval = {"version": VERSION, "contract_sha256": self.child["contract_sha256"],
                    "quote_sha256": fingerprint(quote), "cap_usd_micros": 70,
                    "attempts": 1, "expires_at": self.now + 90, **(approval_patch or {})}
        return check(self.repo, self.packet, self.scope["work_order"], self.scope["work_order_sha256"],
                     self.child["contract"], self.child["contract_sha256"],
                     approval, fingerprint(approval) if approval_digest is None else approval_digest,
                     quote, self.request if supplied is None else supplied, now=self.now)

    def test_upper_cost_rounds_up_and_never_authorizes_send(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")) as connect:
            r = self.preflight()
        connect.assert_not_called()
        self.assertEqual(r["quoted_upper_usd_micros"], 70)  # ceil(12.1) + ceil(46.2) + 10
        self.assertEqual(r["latest_send_at_exclusive"], self.now + 70)
        self.assertEqual(r["attempt_limit"], 1)
        self.assertFalse(r["provider_enforcement_verified"])
        self.assertFalse(r["authorized_to_send"])
        self.assertFalse(r["release_authorized"])
        self.assertEqual(bounded_git(self.repo, "status", "--porcelain"), b"")

    def test_over_cap_mismatch_and_stale_evidence_block(self):
        cases = [
            ({"approval_patch": {"cap_usd_micros": 69}}, "request_exceeds_approved_cap"),
            ({"approval_digest": "f" * 64}, "owner_approval_unverified"),
            ({"approval_patch": {"quote_sha256": "f" * 64}}, "route_quote_unverified"),
            ({"approval_patch": {"contract_sha256": "f" * 64}}, "builder_contract_unverified"),
            ({"approval_patch": {"attempts": 2}}, "single_attempt_required"),
            ({"approval_patch": {"expires_at": self.now + 601}}, "owner_approval_expired_or_outlives_scope"),
            ({"changes": {"expires_at": self.now}}, "stale_or_invalid_route_quote"),
            ({"changes": {"pricing_evidence_sha256": None}}, "pricing_evidence_missing"),
            ({"supplied": b"other request"}, "request_does_not_match_quote"),
            ({"changes": {"output_tokens_max": True}}, "token_bounds_unverified"),
            ({"changes": {"other_fees_upper_usd_micros": -1}}, "pricing_bounds_unverified"),
        ]
        for kwargs, reason in cases:
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(PreflightBlocked, reason):
                    self.preflight(**kwargs)

    def test_checkout_drift_blocks_even_an_otherwise_valid_quote(self):
        (self.repo / "unexpected").write_text("test only")
        with self.assertRaisesRegex(PreflightBlocked, "work_order_or_checkout_unverified"):
            self.preflight()
