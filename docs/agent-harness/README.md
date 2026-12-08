# Agents_365 portable harness: offline execution and evidence

The existing LangGraph Studio remains the control plane. The offline reference
entry point verifies its existing planning ledger, then demonstrates one A2A
message and one OKF concept using a deliberately narrow in-process adapter.
A plan is not execution permission; the local test host supplies a separate
grant for a fixed, read-only inspection.

```sh
PYTHONPATH=orchestrator python -m agent_harness.demo
PYTHONPATH=orchestrator python -m agent_harness.workflow_demo --source-commit "$(git rev-parse HEAD)"
PYTHONPATH=orchestrator python -m unittest discover -s orchestrator/tests -p 'test_agent_harness*.py' -v
```

| Boundary | Contract or policy |
|---|---|
| Model adapter | Typed inspection port; deterministic reference adapter and substitute tested against the same output contract. No SDK credentials or calls. |
| OKF | [OKF v0.3](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) concept producer: Markdown, YAML frontmatter with `type`, `title`. Strict reader accepts this producer profile only. Digest required; body remains inert data. |
| A2A | [A2A 1.0.0](https://a2a-protocol.org/v1.0.0/specification/) SendMessage JSON shape with one JSON data part. Exact version, operation, and payload keys; no HTTP server, Agent Card, task endpoint, file fetching, or streaming. |
| Authorization | Host-supplied principal and tenant, exact task, skill and knowledge digest, grant expires within 15 minutes. Wire cannot grant scope. Unknown operations fail closed. |
| Evidence | Reply binds selected adapter and input, knowledge and output digests. No release or connector authority. Receipts are unsigned and may be retained in the local task journal. |

These controls address selected [OWASP agentic risks](https://genai.owasp.org/top-10-for-agentic-applications-2026/)
around tool misuse, privilege abuse, knowledge poisoning and agent communication.
This is not OWASP certification or full A2A/OKF conformance. JSON/Markdown
interfaces are language-neutral; the reference implementation is Python.

Before any live endpoint: verified workload identity, tenant-bound grants with
revocation, egress allowlists and timeouts, production-grade idempotency and redacted audit,
pinned signed Agent Card/discovery policy, and conformance tests with an external
alternate-language client. Provider integration must pass the same output and
scope gates, plus budget limits and model evaluation. No live traffic is enabled
by this slice.

## Task-local context and state

`Journal.dispatch` is the harness entry point for hosts. Requests cannot select
prior conversation context or grant themselves permissions. The trusted host
supplies a short-lived task binding and a pinned skill version and planning
digest. The dispatcher checks the binding before touching state, rechecks it
after acquiring the transaction lock, and calls the tenant/task/pin-aware
knowledge source only on a new authorized execution. The general knowledge
format remains separate from the versioned inspector and per-task journal.
The smoke uses synthetic knowledge, not user profiles or past conversations.
The context-enabled skill `inspect-knowledge@2` requires a separate context grant
with the same task, principal and tenant, plus exact read scope and two time
selectors. It passes canonical context to the inspector only on a new
authorized dispatch. The receipt binds ontology, context and source versions
without persisting raw fact or memory text. Replaying with different context
scope or timestamps is rejected.

The SQLite reference journal serializes local dispatch. An exact authorized
replay returns the committed bytes even after reopen without calling the
adapter or loading knowledge; conflicting reuse is denied. Failure or expiry
before commit rolls back the receipt. SQLite cannot make arbitrary external
side effects atomic, so this path only supports the offline read-only skill.
The local journal stores bounded response metadata; do not treat it as a
shared multi-tenant or redacted production audit store.

## End-to-end graph and evaluation

The synthetic demo verifies the 15-role Studio **planning** ledger, then runs a
separate three-node **execution** graph: a parent reference inspection, a
dependent record inspection, and a scoped review that requires both receipts.
LangGraph schedules from a host-pinned manifest. Every node requires its own
lease; a separate, expiring graph permit cannot come from a planning receipt.
The journal reserves one manifest per tenant/run across restarts. Downstream
request IDs bind exact predecessor receipt digests. The demo reopens
the SQLite journal and verifies byte-identical replay without rereading sources
or invoking agents again. The local journal serializes commits even when
independent graph nodes are eligible together; this is not a distributed queue.

This is a harness wiring test, not the separate three-application-agent proof.

The evaluation bridge compares an independently pinned, declared reference case
against its canonical journal output using the existing Studio scorecard.
The demo scores the predeclared root case; the downstream case demonstrates
context and lineage, not model quality. Cost and baseline remain explicitly
unmeasured/not supplied. The evaluation cannot authorize routing, promotion, or
release; those decisions remain with the existing human approval gates. No
LangSmith upload, paid inference, or external data access is needed.

User feedback, evaluation data and version promotion remain outside the live
context loader. No automatic changes to skills, knowledge, policy, or grants.

## Separate context from memory and business data

The ontology is versioned and pinned to the task grant. It declares the root
entity type, allowed relationship triples and which memory layers are relevant
for the intent. The context resolver follows only authorized links, rechecks
source tenant and subject, and caps graph depth, rows, and output size. It does
not guess the customer or reuse previous agent conversation. Unknown or missing
records stay explicit in the context and do not authorize an action.

Business records and graph edges come from separate read ports from memory:

- Episodic: tenant and entity scoped events or outcomes.
- Semantic: tenant and entity scoped curated summaries and business knowledge.
- Global: explicitly approved general reference material only, never tenant rows.
- Context: a short-lived packet for one task with source versions and a digest;
  not fed back into memory or authority automatically.

Select both effective time and knowledge time, following the distinction between
business and system time in [bitemporal data](https://www.ibm.com/docs/en/db2/12.1.x?topic=bt-querying).
This reference implementation is ontology-first. Evaluate [BM25 lexical ranking](https://www.elastic.co/docs/reference/elasticsearch/index-settings/similarity)
only inside the authorized evidence set for unstructured material; never use
ranking to grant access or supplant exact graph links and temporal filters.
No production index, CRM adapter, or automatic memory promotion is enabled.
