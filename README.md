# Agents_365
Agents that you need 365 days a year

## Agent 01 — Meeting-to-Action

A local-first LangGraph agent for meeting minutes, action items, evidence-linked decisions and draft follow-up emails. No external write permissions or autonomous sending.

- [Source and setup](meeting-to-action/README.md)
- [Example output](meeting-to-action/sample-output.md)
- [Tests](meeting-to-action/tests/test_agent.py)

Status: MVP; deterministic demo available. Full LangGraph runtime and live model verification pending.

## Workflow architecture

```mermaid
flowchart TD
    A[Authorized transcript] --> B[Extract structured items]
    B --> C[Verify evidence and fields]
    C -->|Invalid items and retry available| B
    C -->|Accepted or retry exhausted| D[Draft minutes and email]
    D --> E[Human review and export]
```

## Continuous integration

[View automated test runs](https://github.com/prasanthihomescapes-sys/Agents_365/actions/workflows/meeting-to-action.yml). CI installs dependencies, imports LangGraph, runs unit tests and executes the demo graph. A green result must be verified separately.

## Public demonstration deployment

Deploy on [Streamlit Community Cloud](https://share.streamlit.io/) using repository `prasanthihomescapes-sys/Agents_365`, branch `main`, entry point `streamlit_app.py`. No secrets required. The hosted demo accepts no private transcript and does not invoke a model; custom transcript inference is local-only in the full application. Hosting has not yet been activated.


## Adaptive Orchestrator — control plane (v0.1)

[Architecture, contracts, queue, evaluation and isolated client deployment](orchestrator/README.md). The initial governed runtime integrates Meeting-to-Action; the existing public demo remains separate. Crystallization is gated by distinct reviewed outcomes, later holdout evidence and owner approval. CI configured; runtime verification pending.
