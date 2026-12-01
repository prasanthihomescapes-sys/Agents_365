# Agents_365 code index

DX-001 — 2026-11-28. Based on the tracked tree at fdb920c6983a5165c430436b3f43ffe9f7c7f21a plus this documentation/CI change. This is a curated module-level graph, not an automated call graph. Solid arrows indicate managed execution or dependency; dotted arrows indicate support or legacy paths.

## Whole-codebase graph

```mermaid
flowchart TD
  subgraph Entry["Entry points"]
    R["streamlit_app.py"] --> UI["dashboard.py"]
    CL["client_cli.py"]
    LEG["cli.py · app.py · public_demo.py"]
  end
  UI --> DEMO["demo_service.py: fixed fixtures / cache / live gate"]
  DEMO --> RP["resource_policy.py: bounded admission and JSON cache"]
  DEMO --> SB["signal_bus.py"]
  DEMO --> POL
  UI --> POL["access_policy.py: verified identity and grants"]
  POL --> IB
  CL --> SB
  SB --> DC["domain_contracts.py"]
  SB --> CORE["core.py"]
  DC --> CORE
  DC --> AD["adapters.py: schema helpers / legacy registry"]
  DC --> EV["evals/domains.py"]
  DC --> GW["gateway.py"]
  CORE --> GATE["evals/gates.py"]
  CORE --> DB[("Separate domain SQLite DBs")]
  CORE --> GW
  GW --> WE["worker_entry.py"]
  WE --> DW["domain_workers.py"]
  WE --> W["workers.py"]
  DW --> W
  DW --> A["meeting-to-action/agent.py"]
  A --> CH["chain.py"]
  CH --> LC["LangChain Core"]
  A --> LG["LangGraph"]
  CH --> M["Fixture or local Ollama"]
  CH --> IB["inference_broker.py via loopback capability"]
  GW --> IB
  IB --> FIN["financial_policy.py: durable admission ledger"]
  FIN --> SDK["LiteLLM SDK: approved free route or scoped proxy"]
  EV --> ME["evals/meeting.py"]
  EV --> EW["evals/workers.py"]
  DEMO --> GOLD["evals/golden_domains.py"]
  CL --> GOLD
  GOLD --> ME
  LEG -.-> A
  LEG -.-> AD
  LEG -.-> WF["workflow.py: legacy owner-driven workflow"]
  subgraph QA["Release validation"]
    CI["Two GitHub Actions workflows"] --> RC["scripts/release_check.py"]
    RC --> MT["Meeting test suite"]
    RC --> OT["Orchestrator test suite"]
    RC --> UI
    RC --> CL
    MT -.-> A
    MT -.-> CH
    OT -.-> CORE
    OT -.-> SB
    OT -.-> GOLD
  end
  DEP["requirements.txt · nested requirements · Dockerfile"] -.-> Entry
  DOC["README · HLD · product · runbook · engineering records"] -.-> QA
```

## Managed runtime and blast radius

```mermaid
flowchart TD
  U["Owner or synthetic dashboard"] --> S["Validated signal and occurrence key"]
  S --> P["Personal domain runtime"]
  S --> B["Business domain runtime"]
  P --> PD[("Personal DB")]
  B --> BD[("Business DB")]
  P --> PA["Personal adapter generation checks"]
  B --> BA["Business adapter generation checks"]
  PA --> L["Life"]
  PA --> F["Finance"]
  PA --> K["Learning"]
  BA --> E["Executive"]
  BA --> G["Growth"]
  BA --> O["Operations"]
  E --> E1["Meeting → ledger → risk → drafts → briefing"]
  L --> V["Independent rubric logic"]
  F --> V
  K --> V
  E1 --> V
  G --> V
  O --> V
  V --> REV["Owner review; no external actions"]
  KS["Owner kill switch"] -. "disable one identity / generation" .-> BA
  KS -. "disable one identity / generation" .-> PA
```

Separate DB files and allowlists are application boundaries, not separately authenticated OS principals. Both domain runtimes may share a host process, and adapter workers run under the host OS user. The shared gateway and evaluator are common failure domains. Killing Executive Operations stops its internal stages together. Legacy entry points remain outside the six-agent managed registry; do not expose them as production interfaces.

| Component / change | Potential blast radius | Existing containment | Residual risk / required checks |
|---|---|---|---|
| core.py / gates.py | Both domains, task acceptance, rules and audit | Transactions, leases, frozen plans, grades | P0 shared kernel; all core, governance, domain, CLI tests |
| gateway.py / worker_entry.py | All agent launches | Per-agent kill switch, generation fence, timeout, bounded output | P0 shared code; no hostile-code sandbox; OS resource/credential boundary required |
| signal_bus.py / domain_contracts.py | Routing, dedup, editions, both stores | Closed schemas, occurrence IDs, separate DBs | P0 cross-source duplicates and unauthenticated ingress; domain/replay tests |
| evals/* | False pass or false reject across agents | Separate rubric code, goldens, owner review | P0 evaluator shares host; independent deployment and holdouts pending |
| domain_workers.py / workers.py | One task function in principle; import failure can affect all workers | Adapter isolation, rubric rejection, draft-only | Shared module import; test all six and legacy worker regression |
| meeting-to-action/agent.py / chain.py | Executive output, legacy meeting demo; import failure can affect registry startup | Evidence checks, bounded retry, local transport | Semantic errors and shared import coupling; both test suites |
| SQLite / storage | One domain file, potentially whole client if host or disk fails | Separate files, transactions | Encryption, backup/restore, retention and HA not established |
| dashboard.py / streamlit_app.py / demo_service.py / resource_policy.py | Public demo presentation and execution admission | Fixed fixtures, process/session/subject limits, bounded immutable cache, temp DBs | Process-local only; network/OS/session memory exhaustion still possible; concurrent, cache, authorization and UI regression required |
| requirements / Dockerfile / CI | All builds or release integrity | Pinned CI actions, dependency check, release tests | Dependency lock, SBOM and stronger scanning pending |
| docs / ruleset | Maintenance errors or blocked release | PR review, versioned records | Import not automatic; verify saved rules and CI names |

Priority: P0 failures must fail closed. Per-agent quarantine does not guarantee isolation of a hostile process or rollback of contaminated prior outputs. Requalification, dependency lineage and separate workload identities remain required. Keep no customer secrets in public hosting. See [RUNBOOK](RUNBOOK.md).

## Tracked-file inventory

| Path | Purpose |
|---|---|
| `README.md` | Product entry and navigation |
| `LICENSE` | Repository license |
| `.gitignore` | Exclude local artifacts |
| `requirements.txt` | Root dependency entry |
| `streamlit_app.py` | Public dashboard entry |
| `.github/workflows/orchestrator.yml` | Always-run comprehensive release gate |
| `.github/workflows/meeting-to-action.yml` | Always-run meeting regression |
| `scripts/release_check.py` | Preflight, both suites, CLI/dashboard smoke, evidence |
| `meeting-to-action/README.md` | Legacy local setup |
| `meeting-to-action/agent.py` | LangGraph graph and validation |
| `meeting-to-action/chain.py` | LangChain LCEL and local transport |
| `meeting-to-action/app.py` | Legacy private local UI |
| `meeting-to-action/public_demo.py` | Legacy fixture UI |
| `meeting-to-action/requirements.txt` | Framework dependencies |
| `meeting-to-action/sample-output.md` | Example output |
| `meeting-to-action/tests/test_agent.py` | Graph and evidence tests |
| `meeting-to-action/tests/test_chain.py` | LCEL and retry tests |
| `orchestrator/README.md` | Runtime setup and limitations |
| `orchestrator/Dockerfile` | DIY container packaging |
| `orchestrator/requirements.txt` | Runtime dependencies |
| `orchestrator/core.py` | Registry, queue, state, plans, grades, controls, memory and experimental rule lifecycle |
| `orchestrator/gateway.py` | Subprocess invocation and termination |
| `orchestrator/worker_entry.py` | Fixed worker dispatch |
| `orchestrator/domain_workers.py` | Six outcome agents |
| `orchestrator/workers.py` | Deterministic executive internal stages |
| `orchestrator/domain_contracts.py` | Schemas, domain/edition registry |
| `orchestrator/adapters.py` | Shared schemas and legacy registry |
| `orchestrator/signal_bus.py` | Persistent ingress, occurrence identity and recovery |
| `orchestrator/client_cli.py` | Managed owner-local CLI |
| `orchestrator/cli.py` | Legacy CLI |
| `orchestrator/workflow.py` | Legacy owner-driven staged workflow |
| `orchestrator/dashboard.py` | Unified fictional demo |
| `orchestrator/evals/__init__.py` | Evaluation package |
| `orchestrator/evals/gates.py` | Planned/actual conformance grading |
| `orchestrator/evals/domains.py` | Six-agent independent invariants |
| `orchestrator/evals/golden_domains.py` | Known-answer fixtures |
| `orchestrator/evals/meeting.py` | Meeting golden and rubric |
| `orchestrator/evals/workers.py` | Internal worker rubrics |
| `orchestrator/tests/test_core.py` | Queue, state, rule and memory tests |
| `orchestrator/tests/test_governance.py` | Pre-hoc plan and grade tests |
| `orchestrator/tests/test_cohesion.py` | Legacy workflow isolation tests |
| `orchestrator/tests/test_domains.py` | Six-agent golden, scope and kill-switch tests |
| `docs/HLD.md` | High-level design |
| `docs/PRODUCT.md` | Product scope |
| `docs/RUNBOOK.md` | Operations and rollback |
| `docs/JOB_DEMO.md` | Recruiter illustration and walkthrough |
| `docs/CODEINDEX.md` | This index |
| `docs/engineering/DECISIONS.md` | ADR log |
| `docs/engineering/CHANGELOG.md` | Change history |
| `docs/engineering/CHECKPOINTS.md` | Verified evidence and release checkpoints |
| `docs/engineering/LEARNING_KB.md` | Incidents and preventive learning |
| `docs/engineering/DEVELOPMENT_SOP.md` | Engineering procedure and change declarations |
| `docs/engineering/RULESET_SETUP.md` | Owner import instructions |
| `docs/engineering/main-ruleset.json` | Proposed strict main-branch rules |

## Maintenance rule
Update this inventory and dependency/blast-radius map whenever adding, moving or changing a module's responsibility. Inspect the complete diff, record ADR and checkpoints and rerun all required checks. The map is not proof of runtime security.

## INF-001 candidate additions
- `orchestrator/inference_broker.py`: host-owned synthetic-only inference; shared host/process budget and provider availability are residual blast radius. Worker gets temporary loopback token, not provider key.
- `orchestrator/tests/test_inference_broker.py`: mocked provider quota and access denial tests.
- `docs/INFERENCE_SETUP.md`: opt-in secrets, provider quotas and live verification.

## INF-002 impact
SDK dependency is pinned in orchestrator/requirements.txt. Shared dependency and host inference broker can affect builds and host credentials; release review must inspect provenance, transitive inventory, quota and provider policy. No new source files. Existing broker tests cover SDK invocation and provider selection without network inference.

## SEC-001 additions and blast radius
- `.streamlit/config.toml`: secret search, CORS/XSRF, error redaction.
- `orchestrator/access_policy.py`: host-side principal, super-admin and approval policy, one-use grant lifecycle; shared host/identity blast radius, fail closed on restart.
- `orchestrator/tests/test_access_policy.py`: spoofing, non-admin denial, session binding, replay, expiry, revoke and restart tests.
- `docs/SECURITY.md`: policy, threat model, private setup and residual risks.
- Broker now requires host policy grant in addition to fixture, provider and quota gates. UI is not the authority. Secret paths excluded from Git and release preflight. No new external service.

## AUD-001 independent-review preparation
- `docs/engineering/CODE_REVIEW_2026-11-28.md`: static full-codebase review, prioritized blast-radius findings and target controls. Audit is author-assisted, not independent approval. See the source for evidence and acceptance criteria.

## FIN-001 candidate additions
- `orchestrator/financial_policy.py`: single-host durable budget reservation, kill switch and usage evidence; unavailable/mismatched ledger denies remote calls.
- `orchestrator/tests/test_financial_policy.py`: concurrency/restart, monetary cap, replay and stop tests.
- `docs/FINANCIAL_POLICY.md`: provisioning and residual financial risk.
- `docs/engineering/REVIEWER_CONTRACT.md`: independent review role and restrictions.

## FIN-002 additions
- `orchestrator/postgres_budget.py`: external ledger transport and transaction lock; shared financial admission, no runtime DDL.
- `orchestrator/sql/financial_policy.sql`: owner-only schema, immutable history and stop function.
- `orchestrator/sql/runtime_grants.sql`: scoped runtime permissions.
- `orchestrator/tests_pg/test_postgres_budget.py`: real disposable PostgreSQL integration tests.
- `docs/POSTGRES_FINANCIAL_POLICY.md`: hosted setup and residual risks.

## SEC-002 additions
- `orchestrator/security_audit.py`: durable lifecycle validation and current claim evidence.
- `orchestrator/sql/security_audit.sql`: explicit owner migration and append-only runtime access.
- `orchestrator/tests/test_security_audit.py`: lifecycle and denial tests.
- `docs/SECURITY_AUDIT.md`: security audit operation and limitations.

## SEC-003 additions and blast radius
- `orchestrator/resource_policy.py`: lock-protected admission, bounded hashed identity state and immutable JSON LRU with nonwaiting fill exclusion; shared public-demo failure domain, no distributed/OS isolation.
- `orchestrator/demo_service.py`: fixed-fixture snapshot, validated controls, admission before work/grants, deterministic-only cache, uncached live path using existing policy and broker.
- `orchestrator/tests/test_resource_policy.py`: concurrent burst, rate/capacity/expiry/cancellation and bounded cache regressions.
- `orchestrator/tests/test_demo_service.py`: fixed fixture/control isolation, fresh copies, failure exclusion, live/replay denial and overload preserving grants.
- `docs/RESOURCE_PROTECTION.md`: limits, semantics, verification, residual risks and rollback.
- `orchestrator/dashboard.py` uses the service and labels overload/cache outcomes; `scripts/release_check.py` adds interactive cache/overload/control smoke.

## SEC-005 additions and blast radius
- `orchestrator/tester_auth.py`: standard-library hash configuration, bounded login admission, opaque browser-bound expiring sessions; independent of OIDC/live authorization.
- `scripts/create_tester_pack.py`: operator-only random code generator; writes private files outside repository, no overwrite or credential stdout.
- `orchestrator/tests/test_tester_auth.py`: credential/session/rate/concurrency/capacity/authority and pack-generation regressions.
- `docs/TESTER_ACCOUNTS.md`: account setup, exact limits, rotation, reviewer F-17/F-18, integration and release gates.
- `orchestrator/dashboard.py` consumes tester service for login/logout; `orchestrator/demo_service.py` revalidates sessions and accounts per-tester resource use; `orchestrator/resource_policy.py` comment clarifies caller-owned rate keys.
- `scripts/release_check.py` rejects tracked private packs and checks tester UI with live availability mocked on; `.gitignore` excludes generated packs. No dependency, financial schema or live Principal changes.

## AUTH-001 additions and blast radius
- `orchestrator/neon_auth.py`: bounded HTTPS client, strict verified identity, explicit
  administrator pin, enrollment limits and browser-bound revocable session registry.
- `orchestrator/neon_login.py`: private password/OTP forms and safe status messages.
- `orchestrator/tests/test_neon_auth.py`: claim spoofing, pin changes, replay, expiry,
  logout races, outage, bounded storage/concurrency/mail and live-authority denial.
- Dashboard and demo service revalidate email sessions before deterministic work;
  new identities cannot enter the existing live/approval policy.
- `scripts/release_check.py`: synthetic enrollment/verification/pinning/login/logout
  and six-fixture UI checks. `docs/NEON_AUTH.md`: private setup and provider evidence.
No dependency or ledger schema change. Host compromise can expose in-memory cookies;
PR #10/#13 integration and actual provider tests remain separate review gates.
