"""Apply the Studio control-plane planning gate before exporting a local recipe."""
from dataclasses import dataclass
from tempfile import TemporaryDirectory

from engineering_roles import ROLES, normalize
from engineering_studio import run_studio
from studio_build_brief import build_brief
from studio_run_status import review_snapshot

from .archive import build_archive
from .catalog import DEFAULT_RECIPE, Recipe, recipe_for
from .recipes.release_notes import line, repository


@dataclass(frozen=True)
class PackageBrief:
    name: str
    audience: str
    repo: str
    recipe: Recipe

    @classmethod
    def checked(cls, name, audience, repo, recipe_id):
        return cls(line(name, 80), line(audience, 100), repository(repo), recipe_for(recipe_id))

    def requirements(self):
        workflow = " then ".join(recipe_id for recipe_id, _ in self.recipe.components)
        composition = f"Required skill order: {workflow}.\n" if workflow else ""
        return normalize(
            self.name, "New feature",
            f"Package a local {self.recipe.id} agent for {self.audience}, scoped to {self.repo}.",
            "Produce a standalone package with a versioned contract, example, and tests.\n"
            f"{self.recipe.purpose}\n{composition}"
            "Do not grant publication, repository mutation, network, or provider authority.",
            "Output a local ZIP only. No credentials, live models or release.",
        )


def plan_package(root, brief):
    request = brief.requirements()
    packet = run_studio(root, request, langgraph=True)
    if packet.get("request") != request or packet.get("status") != "planning_ready_for_owner_review":
        raise ValueError("The Studio planning gate did not verify the package brief.")
    snapshot = review_snapshot(root, packet["job_id"])
    handoff = build_brief(packet, snapshot)
    if (handoff["mode"] != "draft_project_plan" or handoff["release_authorized"] is not False
            or handoff["execution_authorized"] is not False
            or snapshot["verified_roles"] != list(ROLES)):
        raise ValueError("The verified plan cannot be used for this package.")
    evidence = {
        "version": "studio-package-planning-v1", "recipe": brief.recipe.id, "job_id": packet["job_id"],
        "review_packet_sha256": handoff["evidence"]["review_packet_sha256"],
        "role_receipt_sha256": snapshot["role_receipt_sha256"],
        "roles": list(ROLES), "acceptance_checklist": handoff["acceptance_checklist"],
        "independent_qa": "not_run", "publication_authorized": False,
    }
    if brief.recipe.components:
        evidence["components"] = [recipe_id for recipe_id, _ in brief.recipe.components]
    return evidence


def export_package(name, audience, repo, recipe_id=DEFAULT_RECIPE):
    brief = PackageBrief.checked(name, audience, repo, recipe_id)
    with TemporaryDirectory(prefix="agents365-package-plan-") as root:
        planning = plan_package(root, brief)
    return build_archive(brief, planning, brief.recipe)
