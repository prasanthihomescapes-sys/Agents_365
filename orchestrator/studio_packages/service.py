"""Apply the Studio control-plane planning gate before exporting a local recipe."""
from dataclasses import dataclass
from tempfile import TemporaryDirectory

from core import fingerprint
from engineering_roles import ROLES, normalize
from engineering_studio import run_studio
from studio_build_brief import build_brief
from studio_run_status import review_snapshot

from .archive import build_archive
from .catalog import DEFAULT_RECIPE, Recipe, recipe_for
from .recipes import campaign_evidence, campaign_team, local_evidence, meeting_team
from .recipes.release_notes import line, repository


@dataclass(frozen=True)
class PackageBrief:
    name: str
    audience: str
    repo: str
    recipe: Recipe
    application: tuple[str, str] | tuple[str, str, tuple[str, ...]] | None = None

    def application_contract(self):
        if self.application is None:
            return {}
        if self.recipe.id == meeting_team.RECIPE:
            tenant, meeting = self.application
            return {"application_scope": {"tenant": tenant, "meeting": meeting}}
        tenant, campaign, sections = self.application
        return {"application_scope": {"tenant": tenant, "campaign": campaign}, "required_sections": list(sections)}

    @classmethod
    def checked(cls, name, audience, repo, recipe_id, *, application=None):
        if recipe_id == campaign_team.RECIPE:
            if type(application) is not tuple or len(application) != 3:
                raise ValueError("Select an explicit tenant, campaign and section list.")
            tenant, campaign, sections = application
            if not (campaign_evidence.identifier(tenant) and campaign_evidence.identifier(campaign)
                    and type(sections) is tuple and 2 <= len(sections) <= len(campaign_evidence.FIELDS)
                    and all(section in campaign_evidence.FIELDS for section in sections)
                    and len(set(sections)) == len(sections)):
                raise ValueError("Invalid campaign scope or required sections.")
        elif recipe_id == meeting_team.RECIPE:
            if (type(application) is not tuple or len(application) != 2
                    or not all(local_evidence.identifier(value) for value in application)):
                raise ValueError("Select an explicit tenant and meeting ID.")
        elif application is not None:
            raise ValueError("This Studio recipe does not accept an application scope.")
        return cls(line(name, 80), line(audience, 100), repository(repo), recipe_for(recipe_id), application)

    def requirements(self):
        workflow = " then ".join(recipe_id for recipe_id, _ in self.recipe.components)
        composition = f"Required skill order: {workflow}.\n" if workflow else ""
        scope = self.application_contract()
        binding = f" Exact application scope digest: {fingerprint(scope)}." if scope else ""
        return normalize(
            self.name, "New feature",
            f"Package a local {self.recipe.id} agent for {self.audience}, scoped to {self.repo}.",
            "Produce a standalone package with a versioned contract, example, and tests.\n"
            f"{self.recipe.purpose}\n{composition}"
            "Do not grant publication, repository mutation, network, or provider authority.",
            "Output a local ZIP only. No credentials, live models or release." + binding,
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
    if scope := brief.application_contract():
        evidence["application_contract_sha256"] = fingerprint(scope)
    if brief.recipe.components:
        evidence["components"] = [recipe_id for recipe_id, _ in brief.recipe.components]
    return evidence


def export_package(name, audience, repo, recipe_id=DEFAULT_RECIPE, *, application=None):
    brief = PackageBrief.checked(name, audience, repo, recipe_id, application=application)
    with TemporaryDirectory(prefix="agents365-package-plan-") as root:
        planning = plan_package(root, brief)
    return build_archive(brief, planning, brief.recipe)
