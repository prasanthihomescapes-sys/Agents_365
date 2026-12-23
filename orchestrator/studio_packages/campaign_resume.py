"""Exact-byte resume for the local campaign review, never a grant of authority."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from .archive import contract_for, doc
from .recipes.campaign_evidence import LIMIT, parse, shape
from .recipes.campaign_review_decision import MAX_REPORT
from .recipes.campaign_team import RECIPE, render_report, run
from .service import PackageBrief

VERSION = "campaign-review-envelope@1"
MAX_ENVELOPE = 256 * 1024


@dataclass(frozen=True)
class CampaignReview:
    contract: bytes
    source: bytes
    source_format: str
    report: dict


def pack_review(item):
    report = render_report(item.report)
    if (item.report["status"] != "ready_for_human_review"
            or item.report["execution_authorized"] is not False
            or item.report["release_authorized"] is not False):
        raise ValueError("No reviewable draft.")
    if (not 0 < len(item.contract) <= 4096 or not 0 < len(item.source) <= LIMIT
            or not 0 < len(report) <= MAX_REPORT or item.source_format not in ("json", "csv")):
        raise ValueError("Unsupported review envelope contents.")
    raw = doc({"version": VERSION, "source_format": item.source_format,
               "contract_utf8": item.contract.decode("utf-8"), "source_utf8": item.source.decode("utf-8"),
               "report_utf8": report.decode("utf-8")})
    if len(raw) > MAX_ENVELOPE:
        raise ValueError("Review envelope exceeds its limit.")
    return raw


def resume_review(raw, pin):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_ENVELOPE:
        raise ValueError("Review envelope exceeds its limit.")
    if type(pin) is not str or re.fullmatch("[a-f0-9]{64}", pin) is None or sha256(raw).hexdigest() != pin:
        raise ValueError("The review does not match the separately retained digest.")

    def collect(items):
        values = dict(items)
        if len(items) != len(values):
            raise ValueError("Duplicate review envelope key.")
        return values

    values = json.loads(raw.decode("utf-8"), object_pairs_hook=collect)
    shape(values, "version", "source_format", "contract_utf8", "source_utf8", "report_utf8")
    source_format = values["source_format"]
    if values["version"] != VERSION or source_format not in ("json", "csv"):
        raise ValueError("Unsupported review envelope.")

    def field(name, limit):
        if type(values[name]) is not str:
            raise ValueError("Expected a UTF-8 text field.")
        result = values[name].encode("utf-8")
        if not 0 < len(result) <= limit:
            raise ValueError("Review field exceeds its limit.")
        return result

    contract, source, saved = field("contract_utf8", 4096), field("source_utf8", LIMIT), field("report_utf8", MAX_REPORT)
    parsed = parse(contract)
    try:
        scope = parsed["application_scope"]
        brief = PackageBrief.checked(parsed["agent"], parsed["audience"], parsed["repository"], RECIPE,
                                     application=(scope["tenant"], scope["campaign"],
                                                  tuple(parsed["required_sections"])))
    except (TypeError, KeyError) as exc:
        raise ValueError("Invalid campaign contract.") from exc
    if contract != doc(contract_for(brief, brief.recipe)):
        raise ValueError("The original scoped contract could not be reproduced.")
    report = run(parsed, source, source_format=source_format)
    if report["status"] != "ready_for_human_review" or render_report(report) != saved:
        raise ValueError("The original report could not be reproduced.")
    return CampaignReview(contract, source, source_format, report)
