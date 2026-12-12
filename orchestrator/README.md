# Adaptive Orchestrator — v0.1

Client-owned control plane for Agents_365. Every managed execution is contract-validated, queued, evaluated, recorded and reviewed. This is an initial implementation, not a hardened production platform.

## Quick start
From the repository root:
```sh
python -m venv .venv
# Activate the environment for your OS
pip install -r orchestrator/requirements.txt
cd orchestrator
python cli.py --client client-a --db ./private/client-a.db submit --demo --idempotency-key first-demo
python cli.py --client client-a --db ./private/client-a.db run
python cli.py --client client-a --db ./private/client-a.db show 1
python cli.py --client client-a --db ./private/client-a.db review 1 --owner local-owner --accept
python cli.py --client client-a --db ./private/client-a.db metrics
```
Use the returned task ID rather than 1 in a nonempty database. Run worker instead of run for a continuous queue consumer. For local live inference, start Ollama on the same host and use submit --file <authorized-transcript> (omit --demo). The CLI assumes a trusted OS account; owner strings are audit labels, not authenticated identities.

## DIY isolated container (fictional demo)
```sh
docker build -f orchestrator/Dockerfile -t agents365-orchestrator:0.1 .
docker volume create agents365-client-a
docker run --rm --network none -v agents365-client-a:/data agents365-orchestrator:0.1 --client client-a --db /data/state.db submit --demo --idempotency-key first-demo
docker run --rm --network none -v agents365-client-a:/data agents365-orchestrator:0.1 --client client-a --db /data/state.db run
docker run --rm --network none -v agents365-client-a:/data agents365-orchestrator:0.1 --client client-a --db /data/state.db show 1
```
Use a different container and volume per client. Do not mount host secrets or another client's volume. Use owner-controlled encrypted storage and restricted filesystem permissions. SQLite is not encrypted by this code. Docker example intentionally disables network and supports only the fictional demo. A local-model sidecar requires a separately designed authenticated network boundary.

## Contract and evaluation
Register trusted handlers with identity, version, task kinds, JSON schemas, rubric version, business success metric, effects and budgets. Only draft/read-local effects are admitted. Contract metadata is not an OS sandbox: handlers are trusted code, not arbitrary plugins. The current budget check detects overruns after handler return, rather than preempting execution; implement subprocess isolation and hard timeouts before untrusted workloads. Queue processing is at-least-once, with idempotent submission and lease fencing on result writes. No external side effects allowed. Memory has namespaced keys, explicit owner and bounded TTL; expiration blocks reads but does not erase stored bytes. Task payloads and outputs are persisted locally and need a retention/deletion policy before real customer rollout.

## Crystallization
Single eligible agent: static deterministic route immediately. Multiple eligible agents: optional injected planner selects a registered eligible identity using metadata only; no live LLM planner is wired yet. Route signature includes task kind, policy and candidate contracts. Rules reuse routing choices, never another task's output. Five distinct owner-reviewed inference outcomes are required for a candidate; three later disjoint accepted outcomes matching its route are required for promotion. An owner explicitly promotes. Failure or rejection revokes the active rule; subsequent tasks return to inference. These small counts demonstrate mechanics, not statistically credible production validation. Tests simulate the planner. No automatic code editing or policy escalation. The initial signature deliberately ignores business context; real use requires typed context features, representative holdouts, risk-specific thresholds and independent outcome evaluation.

## Next releases
- Authenticated onboarding, signed contracts, enforced process/tool boundaries, hard timeouts, encrypted storage, retention and access control.
- Local inference routing adapter, token/cost metrics, model/prompt provenance, robust shadow/counterfactual evaluation, drift detection and rollback.
- Workflow DAGs, LangGraph checkpoint integration, controlled knowledge retrieval, outcome telemetry and dashboards.
- Migrate the existing direct demo and CLI to managed invocation; until then only orchestrator CLI invocations are governed.
- Scale-out queue and database, versioned deployment manifests and client-specific setup wizard.

```mermaid
flowchart TD
 A[Client task] --> B[Contract and queue]
 B --> C{Eligible route}
 C -->|Active rule| D[Deterministic dispatch]
 C -->|Multiple candidates| E[Constrained planner]
 C -->|Single candidate| D
 E --> F[Registered handler]
 D --> F
 F --> G[Rubric validation]
 G --> H[Owner review]
 H --> I[Outcome ledger]
 I --> J[Candidate and holdout]
 J -->|Owner approval| D
```

## Evidence-first execution (v0.2)

Independent evaluator code and fixed reference transactions live under evals/. Each attempt freezes a plan before invoking the handler; the host records actual start/completion events, scores conformance, schema and rubric checks, and preserves each attempt grade. Failed grades trigger bounded retries. Exact canonical payload duplicates map to one task across idempotency keys. A new legitimate repetition of an identical payload will need an explicit business occurrence identifier in a future contract version. Agent identity is client/name@version, an audit label rather than an authenticated principal. SQLite triggers prohibit ordinary updates/deletes of plans and grades, not privileged database tampering. The current gate observes one coarse handler invocation only: internal LangGraph nodes and tool calls are not mediated yet. Trusted handlers can bypass the boundary; per-agent process identity, sandbox and capability broker remain mandatory before real client deployment. Golden reference coverage begins with one fixed fictional meeting and negative regression cases; arbitrary transcript semantic correctness and generated prose entailment are not established. No agent may self-certify. Owner-reviewed results remain necessary for rule promotion; production holdouts must be independently curated. CI configured, results not yet verified.

## Adapter isolation and five-agent workflow (v0.3)

All five registered application agents run through a subprocess adapter with a stripped environment, temporary working directory, bounded output and timeout. The trusted in-process handler path is retained for unit-test fixtures only. Per-agent enable/disable controls persist in the client DB, invalidate execution generations, exclude disabled routes, revoke active routing rules, poll in-flight workers and reject stale outputs. POSIX process-group termination is used; Windows termination is child-only. This is process separation, not a hostile-code sandbox: workers still share OS user permissions and can access host resources unless independently sandboxed. No worker credentials are provisioned. Production needs separate service identities, network/filesystem policy, resource quotas, authenticated control plane and out-of-process independent evaluator. Direct legacy demo entry points remain unmanaged.

Run `python cli.py --client client-a --db ./private/client-a.db adapters` to list versions. Disable one agent using `adapter-control risk-deadline@1 --no-enabled --owner local-owner --reason incident` with the same client/db arguments. Use --enabled to explicitly restore eligibility. Blocked tasks are not automatically replayed. Review and recovery of old outputs after re-enable require generation-aware lineage checks, which are not complete yet.

After accepting a meeting task, run `advance <meeting-task-id> --as-of 2026-01-02` with the same CLI prefix; run queued tasks and review outputs, then repeat advance. Ledger deduplicates exact commitments; risk flags explicit ISO dates and unresolved relative dates; follow-up prepares structured drafts with null recipients; briefing consolidates counts and explicitly lists missing optional branches. Mandatory meeting/ledger failures stop their dependent workflow; optional branch failures permit a partial briefing. No agents communicate directly. This is owner-driven progression, not an autonomous DAG scheduler. Branch provenance, occurrence-aware dedup, signed golden release gates, actual tool-level authorization, reactivation approvals and full rollback remain next milestones. CI regression tests added; results not yet verified.

## Six-agent edition architecture (v0.4; recommended entry point)

Use client_cli.py (not the legacy cli.py) for the six-agent system. Executive Operations consolidates the five prior meeting workflows inside one adapter. The legacy registry and direct local meeting demo are retained for regression/compatibility only; they are not part of the six-agent edition registry and must not be exposed as managed production interfaces.

### Run a client locally

From orchestrator/ after installing requirements:
```sh
python client_cli.py --root ./private/client-a --client client-a --edition enterprise sample life-management --occurrence demo-1
python client_cli.py --root ./private/client-a --client client-a --edition enterprise run personal
python client_cli.py --root ./private/client-a --client client-a --edition enterprise show personal 1
python client_cli.py --root ./private/client-a --client client-a --edition enterprise review personal 1 --owner local-owner --accept
python client_cli.py --root ./private/client-a --client client-a --edition enterprise status
```
Use the actual returned task ID. Publish authorized JSON using publish DOMAIN KIND --source SOURCE --occurrence ID --file FILE. Use recover to dispatch signals interrupted between ingress and queue submission. Source and owner labels are not authenticated. Signal identity is domain/source/occurrence/kind; changed content under the same signal identity is rejected. Distinct legitimate occurrences create distinct tasks. The same business occurrence across different source identifiers is not automatically deduplicated.

### Docker fictional demo

Build from repository root: docker build -f orchestrator/Dockerfile -t agents365-orchestrator:0.4 .
Create a separate volume for each client and use --network none. Example:
```sh
docker volume create agents365-client-a-v4
docker run --rm --network none -v agents365-client-a-v4:/data agents365-orchestrator:0.4 --root /data --client client-a --edition enterprise sample life-management --occurrence demo-1
docker run --rm --network none -v agents365-client-a-v4:/data agents365-orchestrator:0.4 --root /data --client client-a --edition enterprise run personal
```
Personal, Executive, Business and Enterprise editions are static registry allowlists. Separate domain DBs enforce task routing and store separation at the application boundary; this is not authenticated RBAC or hostile-code OS isolation. One owner-local process can access both. Use separate OS identities/containers, private encrypted storage and a permission broker before processing customer data.

Public dashboard: streamlit run streamlit_app.py from repository root. It executes fictional fixtures via adapters in temporary DBs, exposes edition selection and simulated kill switches, and accepts no private data. Real notifications, read-only connectors, actual travel planning, live financial sources, market research, durable private dashboard, automated cross-domain scheduling and signed independent eval release gates are pending. Executive internal stages are not yet separately observed by the policy gate; the whole adapter invocation is recorded. Independent rubric code and golden fixtures exist; independent deployment and complete prose verification remain pending.

Tests: python -m unittest discover -s tests -v from orchestrator/. See tests/test_domains.py for six golden transactions, scope denial, distinct occurrences, adapter disable and stale-generation acceptance prevention. CI results must be verified separately.

### Repository dogfooding (`dogfood`)

Run all six managed agents read-only against real `Agents_365` git history and engineering docs (`docs/engineering/CHECKPOINTS.md`, `DECISIONS.md`, `LEARNING_KB.md`) into a temporary or ignored state directory:
```sh
python client_cli.py --root ./private/dogfood --client local-dogfood --edition enterprise dogfood --repo .. --out ./private/dogfood/evidence.json --strict
```
- Deterministic CI mode (default) preserves the `demo=True` fixture guardrail in `meeting-to-action/agent.py` while exercising all six agents through process adapters into separate `personal/state.db` and `business/state.db` files.
- All tasks stop in `review` status (never calling `review --accept`), and commit-SHA occurrence keys deduplicate reruns on the same commit.
- Checkpoint drift between `HEAD` and the latest entry in `docs/engineering/CHECKPOINTS.md` is reported as a draft checkpoint record for manual owner inspection.
- For owner-local live Ollama verification of `executive-operations` (`demo=False`) against the extracted repository transcript, start local Ollama on `127.0.0.1:11434`, pull `qwen2.5:3b`, and run:
```sh
python client_cli.py --root ./private/dogfood-live --client local-dogfood --edition enterprise dogfood --repo .. --live-ollama --out ./private/dogfood-live/evidence.json
```
Inspect the returned draft minutes, commitments, and `semantic_review_required: true` rubric flag before recording any manual checkpoint in `docs/engineering/CHECKPOINTS.md`.