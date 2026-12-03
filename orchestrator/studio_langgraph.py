"""An opt-in local LangGraph route for the actual Engineering Studio role workflow."""
import argparse
import json
from tempfile import TemporaryDirectory
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context


class RoutingState(TypedDict):
    completed: int
    blocked_at: str | None


def build_role_graph(roles, step):
    graph = StateGraph(RoutingState)

    def node(role, index):
        def run(state):
            if state["completed"] != index or state["blocked_at"] is not None:
                raise RuntimeError("Unverified Studio transition.")
            sealed = step(role)
            if type(sealed) is not bool:
                raise RuntimeError("Studio role outcome missing or invalid.")
            return {"completed": index + int(sealed), "blocked_at": None if sealed else role}
        return run

    graph.add_edge(START, roles[0])
    for index, role in enumerate(roles):
        graph.add_node(role, node(role, index))
        next_role = roles[index + 1] if index + 1 < len(roles) else END
        graph.add_conditional_edges(role, lambda state: "stop" if state["blocked_at"] is not None else "next",
                                    {"stop": END, "next": next_role})
    return graph.compile()


def run_roles(roles, step):
    # Trace metadata is routing-only; the brief, database, receipts and
    # approval remain in the existing control plane. No remote tracing.
    with tracing_context(enabled=False, parent=False):
        workflow = build_role_graph(roles, step)
        state = workflow.invoke({"completed": 0, "blocked_at": None},
                                config={"recursion_limit": len(roles) + 3, "max_concurrency": 1})
    blocked, count = state["blocked_at"], state["completed"]
    if blocked is None and count == len(roles):
        return None
    if 0 <= count < len(roles) and blocked == roles[count]:
        return blocked
    raise RuntimeError("Studio graph did not report an exact terminal outcome.")


def main():
    from engineering_roles import normalize
    from engineering_studio import run_studio, sample_brief
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", action="store_true", help="Run the built-in fictional coding fixture")
    args = parser.parse_args()
    brief = sample_brief() if args.sample else normalize(
        "Synthetic CSV export", "New feature", "Provide a fictional CSV export.",
        "Export contains the expected synthetic rows", "Do not write to a backend.")
    with TemporaryDirectory(prefix="agents365-graph-") as root:
        packet = run_studio(root, brief, sample=args.sample, langgraph=True)
        print(json.dumps({"engine": "langgraph", "job_id": packet["job_id"],
                          "status": packet["status"], "blocked_at": packet.get("phase"),
                          "verified_roles": [r["evidence"]["role"] for r in packet["roles"]],
                          "release_authorized": packet["release_authorized"]}, sort_keys=True))
        return 2 if packet["status"] == "workflow_blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
