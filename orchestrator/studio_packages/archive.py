"""Deterministic archive writer. No UI, control-plane calls, or connector imports."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .recipes.release_notes import RECIPE

ASSETS = Path(__file__).with_name("recipes")


def doc(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def build_archive(brief, planning):
    scope = brief.repo
    contract = {"agent": brief.name, "audience": brief.audience, "repository": scope,
                "recipe": RECIPE, "capabilities": ["read_explicit_local_input", "write_stdout"],
                "approval": "human_review_required"}
    example = {"repository": scope, "milestone": "Fictional walkthrough", "changes": [
        {"commit": "a" * 40, "summary": "A selected fictional change.", "include": True},
        {"commit": "b" * 40, "summary": "A fictional change left out.", "include": False},
    ]}
    readme = """# Studio agent export

Use Python 3.10 or later. No package installation, credentials, or connection is needed.

1. Extract the ZIP to a new directory and open a terminal there.
2. Run `python -m unittest -v` to exercise the included tests.
3. Run `python agent.py example.json` for a fictional walkthrough.
4. To use it, copy example.json, supply your matching repository and exact full commit
   IDs, write a summary per change, and set include to true or false explicitly.
5. Run `python agent.py your-input.json > release-notes.md` and review the draft.

The build receipt proves the Studio planning step, not independent acceptance,
release approval, deployment readiness, or authority to modify a repository.
The agent has one versioned deterministic skill, not an unrestricted model.
The input is your evidence selection, not independently verified GitHub data.
Nothing is published, merged, or sent. Manifest hashes identify package bytes;
they are not signatures or an approval.
"""
    files = {
        "README.md": readme.encode(), "agent.py": (ASSETS / "release_notes.py").read_bytes(),
        "contract.json": doc(contract), "example.json": doc(example),
        "test_agent.py": (ASSETS / "release_notes_tests.py").read_bytes(),
    }
    files["build_receipt.json"] = doc(planning)
    files["manifest.json"] = doc({"recipe": RECIPE, "files": {n: sha256(b).hexdigest() for n, b in files.items()},
                                  "publication_authorized": False})
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(name)
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED)
    return output.getvalue()
