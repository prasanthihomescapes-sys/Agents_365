"""Run the governed review from Studio without invoking an external tool."""
from dataclasses import dataclass
from hashlib import sha256
from tempfile import TemporaryDirectory

from .archive import contract_for, doc, zip_bytes
from .recipes.release_review import RECIPE, render_report, review
from .recipes.release_review_decision import record
from .service import PackageBrief, plan_package


@dataclass(frozen=True)
class ReviewRun:
    contract: bytes
    evidence: bytes
    report: bytes
    planning: bytes

    @property
    def report_digest(self):
        return sha256(self.report).hexdigest()

    def download(self):
        return zip_bytes({"contract.json": self.contract, "input.json": self.evidence,
                          "release-review.json": self.report, "build_receipt.json": self.planning})

    def feedback(self, reviewer, decision, reason):
        return doc(record(self.contract, self.evidence, self.report, self.report_digest,
                          reviewer, decision, reason))


def run_review(repository, evidence):
    brief = PackageBrief.checked("Release Review", "Engineering", repository, RECIPE)
    contract = contract_for(brief, brief.recipe)
    report = review(contract, evidence)
    with TemporaryDirectory(prefix="agents365-review-plan-") as root:
        planning = plan_package(root, brief)
    return ReviewRun(doc(contract), evidence, render_report(report), doc(planning))
