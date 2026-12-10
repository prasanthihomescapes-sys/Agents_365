"""Fixed recipe catalog. Recipes cannot register themselves or extend authority."""
from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType

from .recipes import campaign_csv, campaign_team, meeting_team, release_notes, release_readiness


@dataclass(frozen=True)
class Recipe:
    id: str
    label: str
    file: str
    purpose: str
    instruction: str
    output: str

    example: Callable[..., dict]
    components: tuple[tuple[str, str], ...] = ()
    decision_tool: str | None = None
    decision_hint: str | None = None
    runtime_requirements: tuple[str, ...] = ()
    support_modules: tuple[str, ...] = ()
    extra_examples: tuple[tuple[str, Callable[[dict], bytes]], ...] = ()


def notes_example(repo):
    return {"repository": repo, "milestone": "Fictional walkthrough", "changes": [
        {"commit": "a" * 40, "summary": "A selected fictional change.", "include": True},
        {"commit": "b" * 40, "summary": "A fictional change left out.", "include": False},
    ]}


def readiness_example(repo):
    return {"repository": repo, "commit": "a" * 40, "checks": [
        {"name": release_readiness.REQUIRED[0], "repository": repo, "head_sha": "a" * 40,
         "status": "in_progress", "conclusion": None, "run_id": 1},
    ]}


def review_example(repo):
    return {**notes_example(repo), **readiness_example(repo)}


def campaign_example(repo, scope, sections):
    examples = {
        "audience": "Fictional community event organisers.",
        "objective": "Collect 20 requests for the event information pack.",
        "offer": "Download the fictional venue checklist.",
        "blockers": "Final event dates have not been confirmed.",
        "measure": "Count completed information-pack request forms.",
    }
    return {"repository": repo, "scope": scope, "records": [
        {"scope": scope, "section": field, "source_id": "fictional-" + field,
         "version": "v1", "value": examples[field]} for field in sections
    ]}


def meeting_example(repo, scope):
    return {"repository": repo, "scope": scope, "notes": (
        "ACTION | M-17 | Nila | 2026-12-14 | Send the sample list.\n"
        "AMEND | M-17 | Nila | 2026-12-16 | Send the sample list."
    )}


DEFAULT_RECIPE = release_notes.RECIPE
RECIPES = MappingProxyType({
    DEFAULT_RECIPE: Recipe(
        DEFAULT_RECIPE, "Release Notes v1", "release_notes",
        "Draft notes only from explicitly selected change records in the matching repository.",
        "Supply full commit IDs, a summary per change, and an explicit include flag.", "release-notes.md", notes_example),
    release_readiness.RECIPE: Recipe(
        release_readiness.RECIPE, "Release Readiness v1", "release_readiness",
        "Report missing, wrong-commit, pending, or failed CI evidence without granting approval.",
        "Supply the exact candidate commit and at most one record for each required Agents_365 CI workflow.",
        "release-readiness.json", readiness_example),
    "release-review@1": Recipe(
        "release-review@1", "Release Review v1", "release_review",
        "Assess exact-commit CI first, then draft selected notes for the same candidate only when the checklist is complete.",
        "Supply the exact candidate, CI records, and change records including the candidate itself.",
        "release-review.json", review_example, ((release_readiness.RECIPE, "release_readiness"),
                                                (release_notes.RECIPE, "release_notes")),
        decision_tool="release_review_decision"),
    campaign_team.RECIPE: Recipe(
        campaign_team.RECIPE, "Campaign Brief Team v1", "campaign_team",
        "Build a cited campaign brief from scoped local evidence; review and repair once, never publish.",
        "Provide one local record per required section with matching tenant and campaign IDs. "
        "For CSV use the example.csv header and run agent.py with --source-format csv.", "campaign-brief.json",
        campaign_example, tuple(zip(campaign_team.STEPS, ("campaign_evidence", "campaign_draft", "campaign_review"))),
        runtime_requirements=("langgraph>=1,<2", "langsmith>=0.16.6,<0.17"),
        decision_tool="campaign_review_decision",
        decision_hint="For CSV add --source-format csv and reuse the exact CSV input.",
        support_modules=("campaign_csv", "local_evidence"), extra_examples=(("example.csv", campaign_csv.example),)),
    meeting_team.RECIPE: Recipe(
        meeting_team.RECIPE, "Meeting Follow-up Team v1", "meeting_team",
        "Turn scoped local notes into source-linked draft actions. Never send or schedule anything.",
        "Use one line per action: ACTION | item ID | owner | YYYY-MM-DD | task. "
        "Use AMEND in place of ACTION to update an earlier item ID. Other lines block the draft.",
        "meeting-follow-up.json", meeting_example,
        tuple(zip(meeting_team.STEPS, ("meeting_extract", "meeting_compose", "meeting_review"))),
        runtime_requirements=("langgraph==1.2.25", "langsmith==0.16.6"),
        support_modules=("local_evidence",)),
})


def recipe_for(recipe_id):
    if not isinstance(recipe_id, str) or recipe_id not in RECIPES:
        raise ValueError("Unknown Studio recipe.")
    return RECIPES[recipe_id]
