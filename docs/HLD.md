# High-level design — Agents_365
Version: 0.4 development baseline; recorded 2026-11-28. Status: architecture approved; production readiness not established.

## Purpose and constraints
Client-owned personal/business productivity runtime. Owner retains execution authority. Read authorized records, produce reminders/recommendations/drafts; no autonomous sends, payments, bookings or source modification. Six outcome agents, edition-based activation, dedicated client deployment.

## Logical architecture
```mermaid
flowchart TD
 S[Authorized source signals] --> B[Deterministic signal bus]
 B --> P[Personal control plane and DB]
 B --> W[Business control plane and DB]
 P --> G[Scoped adapter gateway]
 W --> G
 G --> A[Six domain workers]
 A --> E[Independent evaluation logic]
 E --> R[Owner review and output]
 E --> L[Audit and outcome ledger]
 L --> C[Governed crystallization lab]
 C --> P
 C --> W
 R --> U[Unified owner dashboard]
```
Current implementation: separate application databases and registries; common adapter code, subprocess workers, local evaluation code. Target: independent authenticated workload identities, per-domain isolated containers, external evaluator and capability broker. No cross-domain raw-data sharing.

## Components
| Component | Current responsibility | Target enhancement |
|---|---|---|
| Signal bus | Persistent source/occurrence keys, validation, replay-safe queue handoff | Authenticated connectors, cross-source reconciliation |
| Control plane | Deterministic policy, contracts, task state, leases, pre-hoc plans, grades | HA scheduler, signed contracts, DAG and operation-level gates |
| Adapter | Child process, timeout, kill switch, generation fencing | OS isolation, deny-by-default network, credentials broker, resource quotas |
| Evaluation | Independent code, golden fixtures, schema/plan conformance | Separate evaluator deployment, signed regression gates, semantic holdouts |
| Memory | Namespaced TTL and local state | Provenance, retention, encryption, contamination quarantine |
| Crystallization | Experimental routing candidates, reviewed evidence, explicit promotion | Counterfactual evaluation, drift checks, safe fallback |
| Dashboard | Fictional public demonstration | Authenticated private owner UI |

## Agents and interfaces
Six adapters: Life Management (reminders); Personal Finance (integer minor-unit summaries); Learning & Growth (progress); Executive Operations (five internal meeting workflows); Business Growth (pipeline); Business Operations (variance). Closed JSON schemas in domain_contracts.py. Each adapter receives a task payload only and returns structured JSON; no direct inter-agent calls. Edition allowlists in domain_contracts.py. Future agent requirements: versioned identity, schema, permission declaration, golden transaction, independent rubric, timeout, rollback and owner approval.

## Execution and failure model
Signal -> validate -> dedup -> queue -> route -> freeze plan -> execute through adapter -> evaluate -> owner review. Failed grades retry within budget. Kill switch blocks routing, invalidates generation, kills in-flight process when polled, rejects stale outputs. Mandatory dependency failure pauses its workflow; optional failures explicitly mark degraded results. Full provenance and requalification pending. Lease processing is at-least-once, not exactly-once; external actions remain prohibited.

## Deployment and trust boundaries
Local client CLI or dedicated Docker volume per client; separate personal/business DB files. Public Render dashboard uses fictional fixtures and temporary DBs only. No client credentials or private records in public hosting. Separate OS user/container boundaries and authenticated permissions required before real client rollout. Current SQLite data unencrypted; use encrypted storage and define retention. Owner labels are not authenticated principals.

## Nonfunctional targets (proposed, not measured)
Fail closed on permission or schema violations; no irreversible actions; 100% critical golden checks; no cross-domain reads through managed routing; bounded worker runtime; reproducible tests and auditable releases. Production SLOs and load/security tests pending.

## Maintenance
See engineering/DEVELOPMENT_SOP.md, DECISIONS.md, CHANGELOG.md, CHECKPOINTS.md and LEARNING_KB.md. See RUNBOOK.md for operating procedures. Product scope in PRODUCT.md. Changes to architecture must supersede an ADR and update this document.

## JD-001 framework composition
Meeting extraction uses LangChain Core LCEL (ChatPromptTemplate, RunnableLambda, strict JSON validation, JsonOutputParser) inside LangGraph's extract node; the graph validates evidence, conditionally retries at most twice, then drafts. Public fixtures use deterministic transport; private local inference uses fixed loopback Ollama, no redirects/proxies. Live inference remains unverified. The control plane independently grades returned results.

## Maintenance navigation
[CODEINDEX.md](CODEINDEX.md) maps implementation and residual blast radius. [JOB_DEMO.md](JOB_DEMO.md) illustrates LangChain inside LangGraph. The [ruleset guide](engineering/RULESET_SETUP.md) describes release protection; activation is separate from the versioned JSON proposal.

## INF-001 candidate trust boundary
Optional fixed-fictional remote inference: adapter → host-owned loopback capability broker → approved OpenAI-compatible provider. Provider keys stay in host. Per-invocation/process quotas and provider quota required; no private data, no automatic fixture masquerading as live. See [setup](INFERENCE_SETUP.md).

## INF-002 LiteLLM-first transport
The host broker now invokes the pinned LiteLLM Python SDK, with OpenRouter free or scoped existing LiteLLM proxy; no additional service required for demo. Provider quotas and package integrity are release gates. Private local Ollama remains separate. See INFERENCE_SETUP.md.

## SEC-001 security policy boundary
Visitor → guest deterministic only OR verified Google OIDC → subject/session-bound request → super-admin approval → single-use host-side grant → broker checks → LiteLLM. See [security policy](SECURITY.md). Process-local approvals fail closed on restart; durable audit and OS isolation pending.

## FIN-001 candidate financial gate
Host broker must commit a durable per-request reservation before calling LiteLLM; immutable ledger identity, daily/lifetime and user/grant limits, conservative monetary cap and persistent kill switch. Single-host persistent SQLite only; external distributed store pending. See [financial policy](FINANCIAL_POLICY.md).

## FIN-002 candidate hosted storage
Financial admission uses a shared external PostgreSQL ledger (transaction lock, database UTC clock, runtime role separate from owner), or local persistent SQLite for DIY. Missing store denies live; no automatic reset or fallback. See [PostgreSQL policy](POSTGRES_FINANCIAL_POLICY.md).

## SEC-002 candidate
Durable authorization events and atomic claim-to-financial-reservation checks; session grants remain volatile. See [security audit](SECURITY_AUDIT.md).

## SEC-003 candidate admission and deterministic cache
Dashboard -> fixed-fixture demo service -> process/session/verified-subject
admission -> immutable bounded deterministic cache OR approved uncached live run
-> existing managed Client, adapter, evaluator and broker gates. Overload rejects
immediately before DB/worker creation or grant consumption; cache hits remain
rate limited. Cache contains only fictional passed results with controls and
fixture digest in its key, returning independent copies. See
[resource protection](RESOURCE_PROTECTION.md) for exact bounds, test coverage and
residual CPU/RAM, network, restart and multi-process limitations. CLI/legacy entry
points remain owner-local and outside this public execution boundary.

## SEC-005: separate demo identity
Private generated code -> bounded login admission -> opaque session bound to the
server browser session -> revalidation before each demo run -> per-tester resource
subject -> deterministic fixture cache/runner. Tester identities never enter OIDC
Principal, administrator, approval or broker authority. Session/config bounds and
rotation are specified in [tester accounts](TESTER_ACCOUNTS.md). No persistent
authentication database or new dependency. Hosted ledger setup remains a separate
reviewed migration; later PR #8/#10/#13 integration is not implied by this branch.

## AUTH-001: verified email identity, separate execution authority
Password/OTP form -> bounded HTTPS Neon client -> provider session verification ->
browser-bound opaque host token -> revalidation at rerun/execution -> per-account
fictional fixture admission. Exact issuer/user-ID/verified-email pin classifies the
administrator, without a live Principal or browser financial approval capability.
Provider cookies remain host-private and never enter the fixture cache. See
[Neon login](NEON_AUTH.md) for operating limits and external verification gates.
