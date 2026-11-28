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

## Framework illustration — actual implementation

```mermaid
flowchart TD
    A["Executive Operations adapter"] --> B["domain_workers.executive"]
    B --> S
    subgraph LG["LangGraph StateGraph — meeting-to-action/agent.py"]
      S([START]) --> X["extract: transcript, attempts, issues"]
      subgraph LC["LangChain Core LCEL — meeting-to-action/chain.py"]
        P["ChatPromptTemplate"] --> T["RunnableLambda: transport"]
        T --> J["RunnableLambda: strict_json"]
        J --> O["JsonOutputParser"]
        F["Public: deterministic fixture"] -.-> T
        M["Local: Ollama loopback"] -.-> T
      end
      X --> P
      O --> V["verify: exact evidence, fields, dedup"]
      V --> Q{"Issues and attempts < 2?"}
      Q -->|Yes, pass feedback| X
      Q -->|No, including exhausted retry| D["draft: minutes and follow-up"]
      D --> E([END])
    end
    E --> W["Ledger → risk → follow-up → briefing"]
    W --> G["Independent evaluator: reject or owner review"]
```

| Code | Actual responsibility |
|---|---|
| [agent.py](../meeting-to-action/agent.py) | StateGraph, nodes, conditional edges, two extraction attempts maximum |
| [chain.py](../meeting-to-action/chain.py) | LCEL prompt, injectable transport, strict JSON envelope validation and parser |
| [domain_workers.py](../orchestrator/domain_workers.py) | Executive Operations integrates meeting output into deterministic internal stages |
| [evals/domains.py](../orchestrator/evals/domains.py) | Independent rubric; failed outputs do not qualify for owner review |
| [test_chain.py](../meeting-to-action/tests/test_chain.py) | Fixture, prompt, malformed JSON, successful correction and retry exhaustion |

The exhausted retry path can still create a draft inside LangGraph, but unresolved validation errors fail the managed independent rubric. Exact evidence matching is not general semantic proof. LangGraph state is invocation-local; the separate orchestrator persists task state in SQLite, not a LangGraph checkpointer. Public transport is deterministic, not live inference; local Ollama remains to be tested on a real running model.

### 30-second recruiter explanation
LangChain Core composes the extraction pipeline. LangGraph controls its state, evidence verification and bounded correction loop. The deterministic control plane then checks the result independently, tracks execution and enforces adapter isolation. This keeps model reasoning separate from operational authority.

[Whole-codebase index and blast-radius analysis](CODEINDEX.md).

Optional guarded live mode (candidate): [Inference setup](INFERENCE_SETUP.md). Default remains deterministic. Live provider and grade must be verified separately; no paid or private-data inference approved.

INF-002 candidate: LangChain LCEL → host inference broker → LiteLLM SDK → approved provider. SDK is exercised by mocked CI; actual live inference remains unverified. Public fixtures stay the default.

SEC-001 candidate: select Continue as test user for deterministic demo; signed-in users request a live run and the privately configured super admin must explicitly approve. See [security policy](SECURITY.md). Live OAuth/provider verification pending.
