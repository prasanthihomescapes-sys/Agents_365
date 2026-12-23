"""Draft release notes from explicitly selected commit records. No network or write-back."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

RECIPE = "release-notes@1"
LIMIT = 64 * 1024
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}")
COMMIT = re.compile(r"[a-f0-9]{40}")


def line(value, maximum):
    if not isinstance(value, str) or not 0 < len(value) <= maximum or value != value.strip() or not value.isprintable():
        raise ValueError("Expected bounded, single-line text.")
    return value


def repository(value):
    if not isinstance(value, str) or not REPO.fullmatch(value):
        raise ValueError("Expected a GitHub repository in owner/name form.")
    return value


def keys(value, expected):
    if type(value) is not dict or set(value) != set(expected):
        raise ValueError("Unexpected fields.")


def parse(raw):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError("Duplicate JSON field.")
            out[key] = value
        return out
    def invalid(_):
        raise ValueError("Invalid JSON number.")
    if not 0 < len(raw) <= LIMIT:
        raise ValueError("Input exceeds the supported size or is empty.")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid)


def read(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("Expected a regular input file.")
    with path.open("rb") as source:
        return source.read(LIMIT + 1)


def escaped(value):
    return re.sub(r"([\\`*_\[\]<>#!&])", r"\\\1", value)


def draft(contract, raw):
    keys(contract, ("agent", "audience", "repository", "recipe", "capabilities", "approval"))
    name = line(contract["agent"], 80)
    audience = line(contract["audience"], 100)
    repo = repository(contract["repository"])
    if (contract["recipe"] != RECIPE or contract["capabilities"] != ["read_explicit_local_input", "write_stdout"]
            or contract["approval"] != "human_review_required"):
        raise ValueError("Unsupported contract.")
    source = parse(raw)
    keys(source, ("repository", "milestone", "changes"))
    if repository(source["repository"]) != repo:
        raise ValueError("Input repository does not match the contract.")
    milestone = line(source["milestone"], 100)
    changes = source["changes"]
    if type(changes) is not list or len(changes) > 100:
        raise ValueError("Expected at most 100 change records.")
    seen, included, omitted = set(), [], 0
    for row in changes:
        keys(row, ("commit", "summary", "include"))
        revision = row["commit"]
        summary = line(row["summary"], 250)
        if type(revision) is not str or not COMMIT.fullmatch(revision) or revision in seen or type(row["include"]) is not bool:
            raise ValueError("Expected unique full commit IDs and explicit inclusion.")
        seen.add(revision)
        if row["include"]:
            included.append(f"- {escaped(summary)} ([{revision[:8]}](https://github.com/{repo}/commit/{revision}))")
        else:
            omitted += 1
    notes = included or ["No changes were selected; do not treat this as evidence of a release."]
    return "\n".join([
        f"# {escaped(milestone)}", "", "**Draft for human review. Not published.**",
        "", f"Prepared by: {escaped(name)}", f"Audience: {escaped(audience)}",
        "", "## Changes", *notes, "",
        f"Included: {len(included)}. Not selected: {omitted}. Input SHA-256: `{sha256(raw).hexdigest()}`.",
        "Summaries and selections are operator-supplied; this agent does not verify CI or release status.", "",
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local commit evidence JSON.")
    args = parser.parse_args()
    try:
        contract = parse(read(Path(__file__).with_name("contract.json")))
        output = draft(contract, read(args.input))
    except (OSError, ValueError, TypeError, RecursionError):
        parser.exit(2, "Draft blocked: invalid input, contract, or scope. No output produced.\n")
    print(output, end="")


if __name__ == "__main__":
    main()
