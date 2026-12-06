"""Deterministic archive writer. No UI, control-plane calls, or connector imports."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ASSETS = Path(__file__).with_name("recipes")


def doc(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def build_archive(brief, planning, recipe):
    scope = brief.repo
    contract = {"agent": brief.name, "audience": brief.audience, "repository": scope,
                "recipe": recipe.id, "capabilities": ["read_explicit_local_input", "write_stdout"],
                "approval": "human_review_required"}
    if recipe.components:
        contract["components"] = [recipe_id for recipe_id, _ in recipe.components]
    skills = " + ".join(contract.get("components", [recipe.id]))
    readme = f"""# Studio agent export: {recipe.label}

Use Python 3.10 or later. No package installation, credentials, or connection is needed.

1. Extract the ZIP to a new directory and open a terminal there.
2. Run `python -m unittest -v` to exercise the included tests.
3. Run `python agent.py example.json` for a fictional walkthrough.
4. Copy example.json and supply your own local evidence. {recipe.instruction}
5. Run `python agent.py your-input.json > {recipe.output}` and review the output.

The build receipt proves the Studio planning step, not independent acceptance,
release approval, deployment readiness, or authority to modify a repository.
The package runs versioned deterministic skills: {skills}.
The input is operator-supplied evidence, not independently verified GitHub data.
Nothing is published, merged, or sent. Manifest hashes identify package bytes;
they are not signatures or an approval.
"""
    files = {
        "README.md": readme.encode(), "agent.py": (ASSETS / f"{recipe.file}.py").read_bytes(),
        "contract.json": doc(contract), "example.json": doc(recipe.example(scope)),
        "test_agent.py": (ASSETS / f"{recipe.file}_tests.py").read_bytes(),
    }
    for _, module in recipe.components:
        files[f"{module}.py"] = (ASSETS / f"{module}.py").read_bytes()
    files["build_receipt.json"] = doc(planning)
    files["manifest.json"] = doc({"recipe": recipe.id, "files": {n: sha256(b).hexdigest() for n, b in files.items()},
                                  "publication_authorized": False})
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(name)
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED)
    return output.getvalue()
