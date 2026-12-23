"""Hand one exact-commit CI assessment and notes draft to a human reviewer."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from . import release_notes as notes, release_readiness as readiness
else:
    import release_notes as notes
    import release_readiness as readiness

RECIPE = "release-review@1"
STEPS = (readiness.RECIPE, notes.RECIPE)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def review(contract, raw):
    notes.keys(contract, ("agent", "audience", "repository", "recipe", "capabilities", "approval", "components"))
    if contract["recipe"] != RECIPE or contract["components"] != list(STEPS):
        raise ValueError("Unsupported review contract.")
    source = notes.parse(raw)
    notes.keys(source, ("repository", "commit", "milestone", "changes", "checks"))
    repo, commit = source["repository"], source["commit"]
    common = {key: value for key, value in contract.items() if key != "components"}
    check_input = {key: source[key] for key in ("repository", "commit", "checks")}
    check_raw = canonical(check_input)
    ci = readiness.assess({**common, "recipe": readiness.RECIPE}, check_raw, check_input)
    trace = [{"recipe": readiness.RECIPE, "status": ci["status"], "input_sha256": ci["input_sha256"]}]
    draft = None
    reason = "required_ci_evidence_incomplete"
    if ci["status"] == "reported_checks_complete":
        change_input = {key: source[key] for key in ("repository", "milestone", "changes")}
        change_raw = canonical(change_input)
        proposed = notes.draft({**common, "recipe": notes.RECIPE}, change_raw)
        if any(row["commit"] == commit and row["include"] for row in change_input["changes"]):
            draft, reason = proposed, None
        else:
            reason = "candidate_commit_not_selected_for_notes"
        trace.append({"recipe": notes.RECIPE, "status": "drafted" if draft is not None else "withheld",
                      "input_sha256": sha256(change_raw).hexdigest()})
    else:
        trace.append({"recipe": notes.RECIPE, "status": "not_run", "input_sha256": None})
    return {
        "recipe": RECIPE, "repository": repo, "commit": commit,
        "status": "draft_for_human_review" if draft is not None else "blocked",
        "blocking_reason": reason, "input_sha256": sha256(raw).hexdigest(),
        "steps": trace, "readiness": ci, "release_notes_markdown": draft,
        "release_notes_sha256": sha256(draft.encode()).hexdigest() if draft is not None else None,
        "human_review_required": True, "release_authorized": False,
    }


def render_report(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local review evidence for one exact commit.")
    args = parser.parse_args()
    try:
        contract = notes.parse(notes.read(Path(__file__).with_name("contract.json")))
        output = review(contract, notes.read(args.input))
    except (OSError, ValueError, TypeError, RecursionError):
        parser.exit(2, "Review blocked: invalid input, scope, or contract. No report produced.\n")
    print(render_report(output).decode(), end="")


if __name__ == "__main__":
    main()
