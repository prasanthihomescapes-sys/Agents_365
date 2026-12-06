"""Compile a short Studio brief into a standalone, versioned local agent package."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from studio_package_assets.release_notes import RECIPE, line, repository

ASSETS = Path(__file__).with_name("studio_package_assets")


def doc(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def export_package(name, audience, repo):
    scope = repository(repo)
    contract = {"agent": line(name, 80), "audience": line(audience, 100), "repository": scope,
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
    files["manifest.json"] = doc({"recipe": RECIPE, "files": {n: sha256(b).hexdigest() for n, b in files.items()},
                                  "publication_authorized": False})
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(name)
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED)
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--audience", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        data = export_package(args.name, args.audience, args.repository)
        with args.output.open("xb") as target:
            target.write(data)
    except (OSError, ValueError):
        parser.exit(2, "Export blocked: invalid brief, unavailable destination, or existing output.\n")
    print(sha256(data).hexdigest())


if __name__ == "__main__":
    main()
