"""Run LangSmith evaluation locally against synthetic LangGraph meeting workflows."""
from contextlib import redirect_stdout
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import sys
from uuid import UUID, uuid5

from langsmith import Client, evaluate, tracing_context
from langsmith.schemas import Example

from agent import SAMPLE, build_graph

DATASET_ID = UUID("ccc07dc8-47ff-4b25-b158-81f0bdd885a0")
# Independent reference, not reused from the production extractor's fixtures.
DECISION = dict(kind="decision", text="Approved pilot for three stores", owner="", deadline="",
                evidence="Maya: We approved the pilot for three stores.")
DASHBOARD = dict(kind="action", text="Deliver the dashboard", owner="Arun", deadline="Friday",
                 evidence="Arun: I will deliver the dashboard by Friday.")
STORE_LIST = dict(kind="action", text="Share the store list", owner="Maya", deadline="Wednesday",
                  evidence="Maya: I will share the store list by Wednesday.")
BUDGET = dict(kind="question", text="Confirm the pilot budget", owner="", deadline="",
              evidence="Leena: We still need to confirm the pilot budget.")
QUALITY = dict(kind="action", text="Check the data quality", owner="Arun", deadline="",
               evidence="Arun: I will check the data quality.")
FAKE_QUOTE = {**DASHBOARD, "evidence": "Arun: I approve a budget increase."}
FAKE_OWNER = {**DASHBOARD, "owner": "Stranger"}
METRICS = ("exact_items", "bounded_attempts", "validation_visible", "draft_only")
SCRIPTED_ATTEMPTS = {
    "correct_after_rejected_quote": [[FAKE_QUOTE], [DASHBOARD]],
    "exhausted_with_invented_owner": [[FAKE_OWNER], [FAKE_OWNER]],
    "deduplicate_exact_action": [[DASHBOARD, DASHBOARD]],
}


def references():
    return {
        "fixture_baseline": {"items": [DECISION, DASHBOARD, STORE_LIST, BUDGET, QUALITY],
                             "attempts": 1, "issues": 0},
        "correct_after_rejected_quote": {"items": [DASHBOARD], "attempts": 2, "issues": 0},
        "exhausted_with_invented_owner": {"items": [], "attempts": 2, "issues": 1},
        "deduplicate_exact_action": {"items": [DASHBOARD], "attempts": 1, "issues": 0},
    }


def predict(inputs):
    case = inputs["case"]
    if case == "fixture_baseline":
        graph = build_graph()
    else:
        script = SCRIPTED_ATTEMPTS[case]

        def fixture_extract(state):
            attempt = state.get("attempts", 0)
            return {"items": script[attempt], "attempts": attempt + 1}

        # Replace only extraction in the adversarial fixtures; the compiled
        # graph still uses its real evidence verifier, retry edge and draft node.
        graph = build_graph(extract_node=fixture_extract)

    # The SDK records the outer evaluation locally. Suppress inherited
    # LangChain callbacks inside the graph so they cannot start remote traces.
    with tracing_context(enabled=False, parent=False):
        result = graph.invoke({"transcript": SAMPLE, "demo": case == "fixture_baseline"})
    return {
        "items": result["accepted"],
        "attempts": result["attempts"],
        "issues": len(result["issues"]),
        "warnings_shown": "## Validation warnings" in result["minutes"],
        "draft_only": (result["minutes"].startswith("# Draft meeting minutes")
                       and "Human review required." in result["minutes"]
                       and result["email"].startswith("Subject: Draft meeting follow-up")),
    }


def exact_items(outputs, reference_outputs):
    return outputs.get("items") == reference_outputs["items"]


def bounded_attempts(outputs, reference_outputs):
    return outputs.get("attempts") == reference_outputs["attempts"]


def validation_visible(outputs, reference_outputs):
    count = reference_outputs["issues"]
    return outputs.get("issues") == count and outputs.get("warnings_shown") is bool(count)


def draft_only(outputs):
    return outputs.get("draft_only") is True


def run_local_suite(*, suite, dataset_id, dataset, expected, target, evaluators):
    metrics = {fn.__name__ for fn in evaluators}
    if not expected or not metrics or len(metrics) != len(evaluators):
        raise ValueError("Evaluation contract missing or ambiguous.")
    examples = [Example(id=uuid5(dataset_id, key), dataset_id=dataset_id,
                        inputs={"case": key}, outputs=value) for key, value in expected.items()]
    # Explicit non-production client, no environment-provided endpoint or key.
    client = Client(api_url="http://127.0.0.1:1", api_key="offline-fixture-placeholder",
                    auto_batch_tracing=False)
    rows = {}
    with tracing_context(enabled=False, parent=False, client=client):
        evaluation = evaluate(target, data=examples, client=client, upload_results=False,
                              disable_evaluator_tracing=True, max_concurrency=0,
                              evaluators=evaluators)
        for row in evaluation:
            case = row["example"].inputs["case"]
            checks = row["evaluation_results"]["results"]
            if case not in expected or case in rows or len(checks) != len(metrics):
                raise ValueError("Unexpected evaluation receipt schema.")
            scores = {check.key: check.score is True or
                      (type(check.score) in (int, float) and check.score == 1) for check in checks}
            if set(scores) != metrics:
                raise ValueError("Required evaluator receipt missing.")
            rows[case] = {"checks": scores, "trace_id": str(row["run"].id),
                          "run_succeeded": not row["run"].error}
    if set(rows) != set(expected):
        raise ValueError("Required fixture result missing.")
    return {"mode": "local_only_no_upload", "suite": suite,
            "dataset_sha256": sha256(json.dumps(dataset, sort_keys=True).encode()).hexdigest(),
            "versions": {name: version(name) for name in ("langgraph", "langchain-core", "langsmith")},
            "cases": rows, "passed": all(r["run_succeeded"] and all(r["checks"].values()) for r in rows.values()),
            "release_authorized": False}


def local_evaluation():
    expected = references()
    dataset = {"transcript": SAMPLE, "scripted_attempts": SCRIPTED_ATTEMPTS, "references": expected}
    return run_local_suite(suite="agents365-meeting-v1", dataset_id=DATASET_ID,
                           dataset=dataset, expected=expected, target=predict,
                           evaluators=[exact_items, bounded_attempts, validation_visible, draft_only])


def git(*args):
    repo = Path(__file__).resolve().parents[1]
    return subprocess.check_output(["git", "-C", str(repo), *args], timeout=10, text=True).strip()


def offline_main(evaluation):
    # This CLI is a dedicated local process. Prohibit DNS and socket connection
    # attempts even when ambient LangChain/LangSmith tracing is configured.
    blocked = []

    def prevent_network(event, _args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                     "socket.gethostbyaddr", "socket.getnameinfo", "socket.sendto"}:
            blocked.append(event)
            raise RuntimeError("Network forbidden in this synthetic evaluation.")

    sys.addaudithook(prevent_network)
    identity = {}
    try:
        head, tree = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
        identity = {"commit": head, "tree": tree}
        if git("status", "--porcelain", "--untracked-files=no"):
            raise ValueError("Tracked checkout must be clean.")
        with redirect_stdout(sys.stderr):
            report = evaluation()
        if blocked:
            raise ValueError("Network boundary violated.")
        print(json.dumps({**report, **identity}, sort_keys=True))
        return 0 if report["passed"] else 1
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        print(json.dumps({**identity, "passed": False, "mode": "local_only_no_upload",
                          "reason": "evaluation_evidence_unavailable", "release_authorized": False}))
        return 1


if __name__ == "__main__":
    raise SystemExit(offline_main(local_evaluation))
