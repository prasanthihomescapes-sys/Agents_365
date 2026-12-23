"""Compare explicitly supplied CI records with the Agents_365 required checks."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

RECIPE = "release-readiness@1"
REQUIRED = ("Orchestrator CI", "Studio Docker smoke", "Meeting-to-Action CI")
LIMIT = 64 * 1024


def fields(obj, names):
    if type(obj) is not dict or set(obj) != set(names.split()):
        raise ValueError("Unexpected fields.")


def read(path):
    def pairs(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("Duplicate JSON field.")
        return result
    path = Path(path)
    if not path.is_file():
        raise ValueError("Expected a regular file.")
    with path.open("rb") as source:
        raw = source.read(LIMIT + 1)
    if not 0 < len(raw) <= LIMIT:
        raise ValueError("Unsupported input length.")
    return raw, json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)


def revision(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{40}", value) is not None


def assess(contract, raw, source):
    fields(contract, "agent audience repository recipe capabilities approval")
    repo = contract["repository"]
    if (not isinstance(repo, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}", repo)
            or contract["recipe"] != RECIPE
            or contract["capabilities"] != ["read_explicit_local_input", "write_stdout"]
            or contract["approval"] != "human_review_required"):
        raise ValueError("Unsupported contract.")
    fields(source, "repository commit checks")
    commit, checks = source["commit"], source["checks"]
    if source["repository"] != repo or not revision(commit) or type(checks) is not list or len(checks) > len(REQUIRED):
        raise ValueError("Invalid release scope.")
    seen = {}
    run_ids = set()
    for row in checks:
        fields(row, "name repository head_sha status conclusion run_id")
        name, run_id = row["name"], row["run_id"]
        if (not isinstance(name, str) or name not in REQUIRED or name in seen or row["repository"] != repo
                or not revision(row["head_sha"]) or type(run_id) is not int or not 0 < run_id < 10**18
                or run_id in run_ids or row["status"] not in ("queued", "in_progress", "completed")
                or (row["status"] == "completed" and row["conclusion"] not in (
                    "success", "failure", "cancelled", "skipped", "neutral", "timed_out", "action_required",
                    "stale", "startup_failure"))
                or (row["status"] != "completed" and row["conclusion"] is not None)):
            raise ValueError("Ambiguous or unsupported CI record.")
        seen[name] = row
        run_ids.add(run_id)
    results = []
    for name in REQUIRED:
        row = seen.get(name)
        if row is None:
            state, url = "missing", None
        else:
            if row["head_sha"] != commit:
                state = "wrong_commit"
            elif row["status"] != "completed":
                state = "pending"
            else:
                state = "reported_success" if row["conclusion"] == "success" else row["conclusion"]
            url = f"https://github.com/{repo}/actions/runs/{row['run_id']}"
        results.append({"name": name, "state": state, "source_url": url,
                        "reported_head_sha": row["head_sha"] if row else None})
    success = all(result["state"] == "reported_success" for result in results)
    return {"recipe": RECIPE, "repository": repo, "commit": commit, "checks": results,
            "status": "reported_checks_complete" if success else "blocked",
            "evidence_verification": "operator_supplied_not_independently_verified",
            "human_review_required": True, "release_authorized": False,
            "input_sha256": sha256(raw).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local CI evidence JSON.")
    args = parser.parse_args()
    try:
        _, contract = read(Path(__file__).with_name("contract.json"))
        raw, source = read(args.input)
        output = assess(contract, raw, source)
    except (OSError, ValueError, TypeError, RecursionError):
        parser.exit(2, "Assessment blocked: invalid input, scope, or contract. No report produced.\n")
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
