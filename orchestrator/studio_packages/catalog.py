"""Fixed recipe catalog. Recipes cannot register themselves or extend authority."""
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

    def example(self, repo):
        if self.id == release_readiness.RECIPE:
            return {"repository": repo, "commit": "a" * 40, "checks": [
                {"name": release_readiness.REQUIRED[0], "repository": repo, "head_sha": "a" * 40,
                 "status": "in_progress", "conclusion": None, "run_id": 1},
            ]}
        return {"repository": repo, "milestone": "Fictional walkthrough", "changes": [
            {"commit": "a" * 40, "summary": "A selected fictional change.", "include": True},
            {"commit": "b" * 40, "summary": "A fictional change left out.", "include": False},
        ]}


DEFAULT_RECIPE = release_notes.RECIPE
RECIPES = MappingProxyType({
    DEFAULT_RECIPE: Recipe(
        DEFAULT_RECIPE, "Release Notes v1", "release_notes",
        "Draft notes only from explicitly selected change records in the matching repository.",
        "Supply full commit IDs, a summary per change, and an explicit include flag.", "release-notes.md"),
    release_readiness.RECIPE: Recipe(
        release_readiness.RECIPE, "Release Readiness v1", "release_readiness",
        "Report missing, wrong-commit, pending, or failed CI evidence without granting approval.",
        "Supply the exact candidate commit and at most one record for each required Agents_365 CI workflow.",
        "release-readiness.json"),
})


def recipe_for(recipe_id):
    if not isinstance(recipe_id, str) or recipe_id not in RECIPES:
        raise ValueError("Unknown Studio recipe.")
    return RECIPES[recipe_id]
