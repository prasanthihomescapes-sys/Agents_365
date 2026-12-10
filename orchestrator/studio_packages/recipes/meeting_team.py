"""Turn scoped, structured local meeting notes into source-linked draft actions."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import TypedDict

if __package__:
    from . import local_evidence as common
    from . import meeting_extract as reader, meeting_compose as author, meeting_review as reviewer
else:
    import local_evidence as common
    import meeting_extract as reader
    import meeting_compose as author
    import meeting_review as reviewer

RECIPE = "meeting-follow-up@1"
STEPS = (reader.SKILL, author.SKILL, reviewer.SKILL)


class State(TypedDict, total=False):
    source: dict
    candidate: dict
    review: dict
    receipts: list


def run(contract, raw):
    from langgraph.graph import END, START, StateGraph
    from langsmith import tracing_context

    common.shape(contract, "agent", "audience", "repository", "recipe", "capabilities", "approval",
                 "components", "application_scope")
    scope = contract["application_scope"]
    common.shape(scope, "tenant", "meeting")
    if (contract["recipe"] != RECIPE or contract["components"] != list(STEPS)
            or contract["approval"] != "human_review_required"
            or contract["capabilities"] != ["read_explicit_local_input", "write_stdout"]
            or not all(common.identifier(value) for value in scope.values())):
        raise ValueError("Invalid meeting application contract.")
    source = common.parse(raw)
    common.shape(source, "repository", "scope", "notes")
    if source["scope"] != scope or source["repository"] != contract["repository"]:
        raise ValueError("Input must match the exported repository, tenant, and meeting.")
    notes = source["notes"]
    if (type(notes) is not str or len(notes) > 24000 or notes.count("\n") >= 200
            or any(not char.isprintable() and char != "\n" for char in notes)):
        raise ValueError("Use up to 200 lines and 24,000 characters of plain text.")

    input_pin, contract_pin = sha256(raw).hexdigest(), common.digest(contract)

    def seal(state, skill, value):
        chain = state["receipts"]
        row = {"role": skill, "input_sha256": input_pin, "contract_sha256": contract_pin,
               "previous_receipt_sha256": chain[-1]["receipt_sha256"] if chain else None,
               "output_sha256": common.digest(value)}
        return [*chain, {**row, "receipt_sha256": common.digest(row)}]

    def read_notes(state):
        value = reader.extract(notes)
        return {"source": value, "receipts": seal(state, reader.SKILL, value)}

    def draft(state):
        value = author.compose(deepcopy(state["source"]["rows"]))
        return {"candidate": value, "receipts": seal(state, author.SKILL, value)}

    def review(state):
        value = reviewer.inspect(notes, state["source"], state["candidate"])
        return {"review": value, "receipts": seal(state, reviewer.SKILL, value)}

    graph = StateGraph(State)
    for name, node in (("read", read_notes), ("draft", draft), ("review", review)):
        graph.add_node(name, node)
    graph.add_edge(START, "read")
    graph.add_edge("read", "draft")
    graph.add_edge("draft", "review")
    graph.add_edge("review", END)
    with tracing_context(enabled=False, parent=False):
        result = graph.compile().invoke({"receipts": []}, config={"max_concurrency": 1})
    decision = result["review"]
    ready = decision["draft_matches_source"] and not decision["unresolved"] and decision["action_count"] > 0
    issues = decision["unresolved"] or ([] if ready else [{
        "reason": "no_actions" if decision["draft_matches_source"] else "draft_mismatch"}])
    return {"recipe": RECIPE, "routing": "langgraph", "scope": scope,
            "status": "ready_for_human_review" if ready else "blocked",
            "unresolved": issues, "draft": result["candidate"]["actions"] if ready else None,
            "input_sha256": input_pin, "contract_sha256": contract_pin,
            "role_receipts": result["receipts"], "human_review_required": True,
            "evidence_status": "operator_supplied_not_independently_verified",
            "execution_authorized": False, "release_authorized": False}


def read(path):
    with path.open("rb") as stream:
        return stream.read(common.LIMIT + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        contract = common.parse(read(Path(__file__).with_name("contract.json")))
        report = run(contract, read(args.input))
    except (OSError, TypeError, KeyError, ValueError, RecursionError):
        report = {"status": "blocked_invalid_scope_or_input", "draft": None,
                  "execution_authorized": False, "release_authorized": False}
        print(json.dumps(report, sort_keys=True))
        return 2
    print(json.dumps(report, sort_keys=True))
    return int(report["status"] != "ready_for_human_review")


if __name__ == "__main__":
    sys.exit(main())
