"""Offline one-attempt builder budget check. Never sends a provider request."""
import hashlib
import hmac
import re

from core import fingerprint
from studio_builder_handoff import prepare_builder
from studio_packet_verify import is_digest, keys

VERSION = "studio-model-budget-v1"
USD_MICROS_PER_USD = 1_000_000
TOKENS_PER_RATE_UNIT = 1_000_000
MAX_PAYLOAD_BYTES = 256 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}")
APPROVAL = {"version", "contract_sha256", "quote_sha256", "cap_usd_micros", "attempts", "expires_at"}
QUOTE = {"version", "gateway", "model", "provider", "request_sha256", "input_tokens_upper_bound",
         "output_tokens_max", "input_rate_usd_micros_per_million", "output_rate_usd_micros_per_million",
         "other_fees_upper_usd_micros", "pricing_evidence_sha256", "quoted_at", "expires_at"}


class PreflightBlocked(ValueError):
    """The proposal must not be sent."""


def require(condition, code):
    if not condition:
        raise PreflightBlocked(code)


def pin(document, expected):
    return is_digest(expected) and hmac.compare_digest(fingerprint(document), expected)


def bounded_integer(value, low, high):
    return type(value) is int and low <= value <= high


def check(repo, packet, order, approved_order, child, approved_child,
          approval, approved_approval, quote, request_bytes, *, now):
    require(type(now) is int, "clock_unverified")
    require(keys(approval, APPROVAL) and pin(approval, approved_approval), "owner_approval_unverified")
    require(keys(quote, QUOTE) and pin(quote, approval["quote_sha256"]), "route_quote_unverified")
    require(isinstance(child, dict) and pin(child, approved_child)
            and approval["contract_sha256"] == approved_child, "builder_contract_unverified")
    require(approval["version"] == quote["version"] == VERSION, "unsupported_budget_version")
    require(type(approval["attempts"]) is int and approval["attempts"] == 1, "single_attempt_required")
    try:
        paths = child["context"]["authority"]["allow_paths"]
        expected = prepare_builder(repo, packet, order, approved_order, paths)
        expiry = child["context"]["authority"]["expires_at"]
    except (OSError, ValueError, KeyError, TypeError):
        raise PreflightBlocked("work_order_or_checkout_unverified") from None
    require(expected["contract"] == child, "work_order_or_checkout_unverified")
    require(type(approval["expires_at"]) is int and now < approval["expires_at"] <= expiry,
            "owner_approval_expired_or_outlives_scope")
    require(type(quote["quoted_at"]) is int and type(quote["expires_at"]) is int
            and quote["quoted_at"] <= now < quote["expires_at"]
            and 0 < quote["expires_at"] - quote["quoted_at"] <= 900, "stale_or_invalid_route_quote")
    require(all(isinstance(quote[key], str) and NAME.fullmatch(quote[key]) is not None
                for key in ("gateway", "model", "provider")), "exact_route_required")
    require(is_digest(quote["pricing_evidence_sha256"]), "pricing_evidence_missing")
    require(type(request_bytes) is bytes and 0 < len(request_bytes) <= MAX_PAYLOAD_BYTES
            and is_digest(quote["request_sha256"])
            and hmac.compare_digest(hashlib.sha256(request_bytes).hexdigest(), quote["request_sha256"]),
            "request_does_not_match_quote")
    require(bounded_integer(approval["cap_usd_micros"], 1, 1_000 * USD_MICROS_PER_USD),
            "cap_unverified")
    for key in ("input_tokens_upper_bound", "output_tokens_max"):
        require(bounded_integer(quote[key], 1, 1_000_000), "token_bounds_unverified")
    for key in ("input_rate_usd_micros_per_million", "output_rate_usd_micros_per_million",
                "other_fees_upper_usd_micros"):
        require(bounded_integer(quote[key], 0, 1_000 * USD_MICROS_PER_USD),
                "pricing_bounds_unverified")
    def upper(tokens, rate):
        return (tokens * rate + TOKENS_PER_RATE_UNIT - 1) // TOKENS_PER_RATE_UNIT
    bound = (
        upper(quote["input_tokens_upper_bound"], quote["input_rate_usd_micros_per_million"])
        + upper(quote["output_tokens_max"], quote["output_rate_usd_micros_per_million"])
        + quote["other_fees_upper_usd_micros"]
    )
    require(bound <= approval["cap_usd_micros"], "request_exceeds_approved_cap")
    return {
        "status": "budget_preflight_passed_offline",
        "contract_sha256": approved_child,
        "approval_sha256": approved_approval,
        "quote_sha256": approval["quote_sha256"],
        "request_sha256": quote["request_sha256"],
        "gateway": quote["gateway"], "model": quote["model"], "provider": quote["provider"],
        "latest_send_at_exclusive": min(quote["expires_at"], approval["expires_at"], expiry),
        "attempt_limit": 1, "quoted_upper_usd_micros": bound, "cap_usd_micros": approval["cap_usd_micros"],
        "provider_enforcement_verified": False, "authorized_to_send": False, "release_authorized": False,
    }
