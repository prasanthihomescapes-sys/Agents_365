# Agents_365: LangGraph and LangSmith portfolio case study

## What this demonstrates

A meeting follow-up system should not invent commitments or present a draft as
an authorized action. In Agents_365, a LangChain extraction pipeline runs inside
LangGraph. The graph routes each draft through exact-quote and field verification
and retries only once when validation fails. It produces a reviewable draft; no
email is sent. Unresolved issues are explicit, and the wider orchestrator's
independent rubric rejects a draft with unresolved validation errors.

```mermaid
flowchart LR
  A[Meeting transcript] --> B[LangGraph: extract]
  B --> C[Verify exact quotes, owner and deadline]
  C -->|one bounded retry| B
  C -->|at most two attempts| D[Draft for human review]
  E[Synthetic reference cases] --> F[LangSmith SDK: local evaluation]
  F -->|runs and scores| B
  F --> G[Redacted GitHub CI evidence]
```

## Reproduce it from a clean checkout

Install the project dependencies in a virtual environment from the repository
root. The commands need no model server, API key, or LangSmith account.

```sh
python -m pip install -r requirements.txt
python meeting-to-action/agent.py --demo
python meeting-to-action/portfolio_eval.py
```

The first command installs dependencies. The last two execute deterministic
fixtures without live inference. The evaluation command gives the SDK local
examples and disables uploads; the process disallows outbound connections.
The baseline exercises the normal extraction fixture; the other cases replace
only the extraction node with scripted data. They exercise the real graph,
including its verification, conditional transitions, and drafting behavior.

| Scenario | Expected behavior |
|---|---|
| Fictional meeting baseline | Five exact accepted items; one attempt |
| Fabricated source quote, then corrected extraction | Reject the unsupported quote; one successful retry |
| Invented owner after both attempts | Accept no item; show the unresolved validation warning |
| Duplicate identical action | Keep exactly one copy |

Four checks per case score exact items, attempt bounds, visible validation
results, and draft-only behavior. Missing score rows or false checks fail the
suite; a score cannot grant release authorization. The CI artifact contains the
Git commit and tree, package versions, reference digest, local trace IDs, and
scores. It does not contain transcript text, draft text, or credentials. Local
trace IDs are not hosted links. Review only the artifact whose workflow head
matches the candidate. This is a fixed regression suite, not a claim of semantic
accuracy on real meetings or performance of a live model.

## Engineering Studio LangGraph pilot

```sh
python orchestrator/studio_langgraph.py --sample
python meeting-to-action/studio_portfolio_eval.py
```

This runs the actual Studio fixture through its role nodes, including the
builder and independent verification roles. It writes real receipts into a
disposable local SQLite ledger. Each next role requires a verified seal from
the previous role; an unsealed result routes to stop. The graph's internal
state tracks only routing progress. Existing SQLite transactions and verified
receipts, not an in-memory checkpoint, own durable state. Matching inputs
can replay those receipts without executing sealed work again.

The CLI is an opt-in pilot, not a replacement for the default Studio screen
or the pre-existing offline Docker profile. The same Python entry point
accepts `langgraph=True` in `run_studio`. Standard Orchestrator CI runs the
graph tests with no hosted traces. The two SDK evaluation suites produce
separate reports in the Meeting-to-Action CI artifact.

The Studio suite checks four cases: complete planning, the built-in coding
fixture, a worker that cannot move past delivery, and replay against a receipt
whose associated output has changed. It compares the ordered roles actually
submitted, attempt count, terminal state, re-verified receipt prefix and
absence of release authorization. The references are independent of the
runtime role roster. Changed evidence must stop replay without executing
another role. This is local contract and routing evidence, not proof of live
model quality or of a production deployment.

## How to explain it in an interview

- LangGraph implements explicit state transitions and bounded retries; the
  deterministic application gates, not the model or tracing system, authorize
  actions.
- LangSmith runs fixed-reference evaluators against actual graph executions.
  To add a model later, compare versions on a held-out synthetic dataset rather
  than weakening provenance checks.
- This milestone does not deploy to LangSmith or Render, does not send cloud
  telemetry. The opt-in Studio pilot and the meeting workflow prove separate
  paths; the original Studio default remains available.

References: [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api),
[LangSmith evaluation types](https://docs.langchain.com/langsmith/evaluation-types).
