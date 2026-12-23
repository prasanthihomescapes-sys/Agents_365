"""Deterministic archive writer. No UI, control-plane calls, or connector imports."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ASSETS = Path(__file__).with_name("recipes")


def doc(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def contract_for(brief, recipe):
    contract = {"agent": brief.name, "audience": brief.audience, "repository": brief.repo,
                "recipe": recipe.id, "capabilities": ["read_explicit_local_input", "write_stdout"],
                "approval": "human_review_required"}
    if recipe.components:
        contract["components"] = [recipe_id for recipe_id, _ in recipe.components]
    return {**contract, **brief.application_contract()}


def build_archive(brief, planning, recipe):
    scope = brief.repo
    contract = contract_for(brief, recipe)
    skills = " + ".join(contract.get("components", [recipe.id]))
    directions = (
        "Use Python 3.10 or later with the listed LangGraph dependencies already installed. "
        "Nothing connects to a live service during a run."
        if recipe.runtime_requirements else
        "Use Python 3.10 or later. No package installation, credentials, or connection is needed."
    )
    readme = f"""# Studio agent export: {recipe.label}

{directions}

1. Extract the ZIP to a new directory and open a terminal there.
2. Run `python -m unittest -v` to exercise the included tests.
3. Run `python agent.py example.json` for a fictional walkthrough.
4. Copy example.json and supply your own local evidence. {recipe.instruction}
5. Run `python agent.py your-input.json > {recipe.output}` and review the output.

The build receipt proves the Studio planning step, not independent acceptance,
release approval, deployment readiness, or authority to modify a repository.
The package runs versioned deterministic skills: {skills}.
The input is operator-supplied evidence, not independently verified data.
Nothing is published, merged, or sent. Manifest hashes identify package bytes;
they are not signatures or an approval.
"""
    if "required_sections" in contract:
        example = recipe.example(scope, contract["application_scope"], contract["required_sections"])
    elif "application_scope" in contract:
        example = recipe.example(scope, contract["application_scope"])
    else:
        example = recipe.example(scope)
    files = {
        "README.md": readme.encode(), "agent.py": (ASSETS / f"{recipe.file}.py").read_bytes(),
        "contract.json": doc(contract), "example.json": doc(example),
        "test_agent.py": (ASSETS / f"{recipe.file}_tests.py").read_bytes(),
    }
    for module in [*(module for _, module in recipe.components), *recipe.support_modules]:
        files[f"{module}.py"] = (ASSETS / f"{module}.py").read_bytes()
    for name, render in recipe.extra_examples:
        files[name] = render(example)
    if recipe.runtime_requirements:
        files["requirements.txt"] = ("\n".join(recipe.runtime_requirements) + "\n").encode()
    if recipe.decision_tool:
        files["decision.py"] = (ASSETS / f"{recipe.decision_tool}.py").read_bytes()
        files["README.md"] += r"""
## Record feedback

After reading the exact JSON report, retain its SHA-256 digest. Then run:

```sh
python decision.py --input your-input.json --report {report_file} \
  --report-sha256 YOUR_RETAINED_DIGEST --reviewer YOUR_NAME \
  --decision request_changes --reason "What should change" > decision.json
```

Use acknowledge for a reviewable draft only. It is not an approval. Input,
contract, and report must reproduce the same result before a receipt is printed.
The reviewer name is self-declared and the receipt is local and unsigned.
""".replace("{report_file}", recipe.output).encode()
        if recipe.decision_hint:
            files["README.md"] += ("\n" + recipe.decision_hint + "\n").encode()
    files["build_receipt.json"] = doc(planning)
    files["manifest.json"] = doc({"recipe": recipe.id, "files": {n: sha256(b).hexdigest() for n, b in files.items()},
                                  "publication_authorized": False})
    return zip_bytes(files)


def zip_bytes(files):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(name)
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED)
    return output.getvalue()
