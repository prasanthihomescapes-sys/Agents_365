"""Fixed recipe catalog. Recipes cannot register themselves or extend authority."""
from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType

from .recipes import release_notes, release_readiness


@dataclass(frozen=True)
class Recipe:
    id: str
    label: str
    file: str
    purpose: str
    instruction: str
    output: str

    example: Callable[[str], dict]
    components: tuple[tuple[str, str], ...] = ()
    decision_tool: str | None = None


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
})


def recipe_for(recipe_id):
    if not isinstance(recipe_id, str) or recipe_id not in RECIPES:
        raise ValueError("Unknown Studio recipe.")
    return RECIPES[recipe_id]
