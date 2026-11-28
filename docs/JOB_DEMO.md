# Recruiter demo — LangGraph + LangChain Core

Public URL: https://agents365.onrender.com (verify deployed SHA; may show previous v0.4). Source: meeting-to-action/agent.py (LangGraph StateGraph), meeting-to-action/chain.py (LangChain LCEL), orchestrator/domain_workers.py (executive workflow), orchestrator/evals (independent rubric), orchestrator/core.py (deterministic control plane).

## 90-second walkthrough
1. Select Enterprise and run fictional golden transactions.
2. Open Executive Operations: inspect draft minutes, commitments, evidence and follow-up draft.
3. Explain LCEL prompt -> bounded model transport -> strict JSON -> parser inside LangGraph extract -> verify -> conditional retry -> draft.
4. Inspect independent grade and disable one other adapter; rerun and show unaffected agents.
5. Show GitHub CI logs, tests, HLD and release evidence.

Public demo executes real framework code using deterministic fixture transport, not a live language model. Local private mode supports Ollama via loopback, but a running model has not yet been verified. No account access, sending, payments, or booking. No claim of production-grade sandboxing.

## Local test
Install requirements, run from meeting-to-action: python agent.py --demo. For live local inference run Ollama, pull qwen2.5:3b, then python agent.py --file <authorized transcript> --model qwen2.5:3b. Verify extracted items against the source. Run python scripts/release_check.py from repo root for full release suite. Tests mock local transport to exercise actual LCEL and conditional correction, not model accuracy.
