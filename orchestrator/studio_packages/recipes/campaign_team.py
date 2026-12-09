"""Compose a scoped campaign brief with three local role skills in LangGraph."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import TypedDict

if __package__:
    from . import campaign_csv
    from . import campaign_evidence as evidence, campaign_draft as author, campaign_review as reviewer
else:
    import campaign_csv
    import campaign_evidence as evidence
    import campaign_draft as author
    import campaign_review as reviewer

RECIPE = "campaign-brief-team@1"
STEPS = (evidence.SKILL, author.SKILL, reviewer.SKILL)


class State(TypedDict, total=False):
    selected: dict
    draft: list
    attempt: int
    review: dict
    trace: list
    review_history: list


def run(contract, raw, *, source_format="json", compose=author.compose):
    from langgraph.graph import END, START, StateGraph
    from langsmith import tracing_context

    evidence.shape(contract, "agent", "audience", "repository", "recipe", "capabilities", "approval",
                   "components", "application_scope", "required_sections")
    scope, sections = contract["application_scope"], contract["required_sections"]
    evidence.shape(scope, "tenant", "campaign")
    if (contract["recipe"] != RECIPE or contract["components"] != list(STEPS)
            or contract["capabilities"] != ["read_explicit_local_input", "write_stdout"]
            or contract["approval"] != "human_review_required" or
            not all(evidence.identifier(v) for v in scope.values())
            or type(sections) is not list or not 2 <= len(sections) <= len(evidence.FIELDS)
            or any(section not in evidence.FIELDS for section in sections)
            or len(set(sections)) != len(sections)):
        raise ValueError("Invalid offline campaign contract.")
    if source_format == "json":
        source, adapter = evidence.parse(raw), "campaign.json@1"
    elif source_format == "csv":
        source = campaign_csv.decode(evidence.decode_text(raw), repo=contract["repository"],
                                     scope=scope, max_rows=len(evidence.FIELDS))
        adapter = campaign_csv.ADAPTER
    else:
        raise ValueError("Unsupported campaign source adapter.")
    contract_pin = evidence.digest(contract)
    input_pin = sha256(raw).hexdigest()

    def seal(state, role, value):
        trace = state["trace"]
        previous = trace[-1]["receipt_sha256"] if trace else None
        row = {"role": role, "contract_sha256": contract_pin, "input_sha256": input_pin,
               "previous_receipt_sha256": previous, "output_sha256": evidence.digest(value)}
        return trace + [{**row, "receipt_sha256": evidence.digest(row)}]

    def scout(state):
        selected = evidence.collect(source, repo=contract["repository"], scope=scope, sections=sections)
        return {"selected": selected, "trace": seal(state, evidence.SKILL, {"adapter": adapter, "records": selected})}

    def draft(state):
        attempt = state["attempt"] + 1
        chosen = (sections[0],) if attempt == 1 else sections
        # Draft skill cannot edit the reviewer's frozen evidence.
        prepared = compose({k: dict(v) for k, v in state["selected"].items()}, tuple(chosen))
        return {"attempt": attempt, "draft": prepared, "trace": seal(state, author.SKILL, prepared)}

    def review(state):
        decision = reviewer.inspect(sections, state["selected"], state["draft"], attempt=state["attempt"])
        return {"review": decision, "trace": seal(state, reviewer.SKILL, decision),
                "review_history": state["review_history"] + [decision]}

    graph = StateGraph(State)
    graph.add_node("evidence", scout)
    graph.add_node("draft", draft)
    graph.add_node("review", review)
    graph.add_edge(START, "evidence")
    graph.add_edge("evidence", "draft")
    graph.add_edge("draft", "review")
    graph.add_conditional_edges("review", lambda s: s["review"]["status"] == "request_repair",
                                {True: "draft", False: END})
    with tracing_context(enabled=False, parent=False):
        result = graph.compile().invoke({"attempt": 0, "trace": [], "review_history": []},
                                        config={"recursion_limit": 8, "max_concurrency": 1})
    return {"recipe": RECIPE, "routing": "langgraph", "scope": scope,
            "status": result["review"]["status"], "missing_sections": result["review"]["missing"],
            "attempts": result["attempt"], "role_receipts": result["trace"],
            "review_history": result["review_history"], "source_reads": 1, "source_adapter": adapter,
            "draft": result["draft"] if result["review"]["status"] == "ready_for_human_review" else None,
            "contract_sha256": contract_pin, "input_sha256": input_pin,
            "evidence_status": "operator_supplied_not_independently_verified",
            "human_review_required": True, "execution_authorized": False, "release_authorized": False}


def render_report(report):
    return (json.dumps(report, sort_keys=True) + "\n").encode("utf-8")


def read(path):
    with path.open("rb") as stream:
        return stream.read(evidence.LIMIT + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--source-format", choices=("json", "csv"), default="json")
    args = parser.parse_args()
    try:
        contract = evidence.parse(read(Path(__file__).with_name("contract.json")))
        report = run(contract, read(args.input), source_format=args.source_format)
    except (OSError, TypeError, KeyError, ValueError, RecursionError):
        print(json.dumps({"status": "blocked_invalid_scope_or_input", "draft": None,
                          "execution_authorized": False, "release_authorized": False}, sort_keys=True))
        return 2
    sys.stdout.buffer.write(render_report(report))
    return int(report["status"] != "ready_for_human_review")


if __name__ == "__main__":
    raise SystemExit(main())
