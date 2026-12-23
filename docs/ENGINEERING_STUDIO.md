# Engineering Studio: local review pilot

Apply the cumulative patch to Agents_365 main
`f15994f5185900f5debeabacfc7201913c9f51f9`. The cumulative patch **includes** the previous standalone coding pilot. If
you checked out the Engineering Studio feature branch, do not apply it again.

Launch from the checkout root with Python 3.11 or a compatible environment:

```sh
python -m pip install -r requirements.txt
python -m streamlit run studio_app.py --server.address 127.0.0.1
```

Use the local URL printed by Streamlit. Do not serve this build on a shared
network. Enter a title, type, desired outcome, one acceptance criterion per
line, optional constraints, and a data classification. Do not enter secrets,
personal data, or customer data. Restricted/uncertain briefs are refused,
but self-classification is not automatic data-loss prevention. By default,
files stay in a local temporary directory, not just in browser memory. Set
`AGENTS365_STUDIO_HOME` to a dedicated private directory for deliberate
persistence; delete that directory yourself when the drafts are no longer needed.

| Role | Local output |
|---|---|
| Requirements analyst | Stable acceptance criterion IDs and a structured brief |
| Delivery planner | Ordered handoffs and criterion-linked work items |
| Solution architect | Work-type-specific design questions and boundaries |
| UX/accessibility designer | Interaction review checklist, or explicit no-UI scope |
| Data engineer | Data boundary and migration checklist |
| Infrastructure engineer | Hosting, IaC, compute, backup/restore, capacity and rollback plan |
| Network engineer | Service flow, private routing, ingress/egress, DNS and TLS design |
| Security/privacy reviewer | Threat boundaries, identity, data handling and approval checklist |
| CI and software supply-chain engineer | Build reproducibility, dependencies, artifact verifications |
| Software engineer | Verified-scope fixture patch, or a blocked implementation task |
| Independent code reviewer | Exact-diff review and separate sign-off checklist |
| Independent QA | Recorded fixture checks, or criterion-linked test plan |
| Technical writer | Handoff and runbook checklist |
| Reliability engineer | Operations and rollback checklist |
| Release coordinator | Release gates and owner handoff; no authority to release |

Click **Run the fictional invoice example** to exercise a fixed synthetic
change, create a reviewable patch, and see the three behavioral checks. A
custom brief creates a review packet and never runs code. The builder for
custom briefs stays blocked until a real executor is explicitly authorized
and integrated. The current roles are deterministic drafting and evidence
workers, not LLMs executing arbitrary projects. Download the packet as JSON.

Each role receives a versioned contract and a frozen plan. The coordinator
uses the existing SQLite queue, attempt budget, and generation checks; only
it advances the workflow. Local receipts include source/input, plan, grade
and result digests, with links to preceding receipts. Identical submission
reuses the same job; changed requirements create a new job. A receipt is not
a human approval, an external attestation, or proof that a real system works.

For future real work, use a separately approved repository and pinned
snapshot, an isolated worker with task-scoped permissions, independently
verified results, and explicit controls for every external write. No
deployments, migrations, communications, credentials, paid model calls,
or background improvement proposals are enabled here. Production-grade
authentication and distributed execution are not implemented by this increment.
Human-gated skill improvement uses the versioned registry: deterministic `@1`
defaults stay active until two distinct approvals bind an exact candidate
digest, and rollback restores the prior version. See the Skill registry
workflow in the local workbench.


## Coverage and separation of duties

The v2 roster has 15 roles. Infrastructure proposes what resources exist;
Network proposes what can connect to them; Security evaluates whether access
and data handling meet policy. The CI/build role owns how artifacts are
produced; the Software Engineer owns the application patch. Code Review
inspects the change independently of the builder; QA tests behavior, and
Release cannot take its place or approve its own work.

Keep cost and capacity with Infrastructure, accessibility with UX,
performance and incident readiness with Reliability, and schema changes
with Data unless a project needs a dedicated specialist. These responsibilities
are design and evidence drafts only in the local pilot. Existing 11-role
v1 exports remain verifiable without claiming the new roles ran.

Once someone has approved an exact scope, use
[the staged-patch work-order checker](STUDIO_WORK_ORDERS.md) before handing
the candidate to the independent reviewer.

## Working skills on a real Builder run

The local workbench's **Run approved offline replay** uses the same ordered
skills in either routing mode. Select **Use LangGraph role routing** on the
brief to execute them as a LangGraph chain; the explicit deterministic mode
does not require LangGraph. Requirements verifies the authoritative PRD and fingerprints
each acceptance criterion. Delivery revalidates the exact work order and
projects the approved Builder dispatch. Architecture reads the selected Git
objects and parses Python component and import facts. No source outside the
approved paths is inspected. The Builder receives the resulting dispatch only
after all three checks succeed, then stages the patch through the existing
isolated path. The workbench shows the versions and completed steps beside
the patch. Missing or changed scope stops the run; these roles cannot broaden
the scope or grant permissions. A missing base file, non-Python file or
unparseable existing Python source is reported distinctly.

These are bounded skills: Python structure is not a complete design review,
and checking the PRD digest does not prove its acceptance criteria passed.
Independent QA still needs its own approved run. Other teams' versioned
execution skills are not enabled by this change.

Immediately after staging, **UX** examines direct Streamlit widget calls for
new empty or missing labels. **Data** checks modified JSON, JSONL and CSV
artifacts for structural errors; the Studio application contract additionally
gets its routing schema checked. Both skills read the candidate's exact
staged blobs, use no external services and execute no candidate code. The
workbench reports pass, fail, or not applicable per skill. Findings or
missing evidence prevent the local QA handoff while leaving the patch
available for correction. These are bounded static checks, not a complete
accessibility or data-migration assessment.

The same check path also runs four versioned delivery skills. **Infrastructure**
flags newly introduced unpinned Docker or Containerfile base images.
**Network** flags new container exposure or host-network declarations;
it does not contact hosts. **Security** finds newly introduced high-confidence
credential patterns without showing the matched values. **CI** compiles scoped
Python without running it and checks pip-style `requirements*.lock` entries
for exact pins and SHA-256 hashes. These checks report non-applicability when
no supported file was changed. A result is scoped to staged Git blobs, not
an approval of production infrastructure, dependencies, or network access.
The staged workbench withholds patch text when credential screening finds a
match or cannot finish, while still displaying redacted findings and paths.

### Candidate review and release handoff

The code reviewer compares public top-level Python definitions in the frozen before/after blobs.
A removed definition stops this candidate before QA; the check is not a full compatibility review.
The technical writer checks new relative Markdown link targets (inline links and reference
definitions outside fenced blocks) against the same candidate's Git manifest. It does not fetch
external links or validate heading anchors.

After the separately approved independent QA run, Reliability matches the Builder dispatch and
receipt, then derives the snapshot digest again from the approved candidate. It checks that the
QA result refers to that snapshot and its approved test capsule. Release consumes the reconciled
result and rechecks the specialist findings; a passing run is only ready for **human release
review**, never approved for release. Both routes are read-only at this point and a missing or
unverified result cannot be promoted. No credential, push, merge, or deployment is granted.

### Rehearse the complete engineering loop

The release CI job runs `scripts/studio_team_dogfood.py` on a disposable checkout of its exact
commit. It stages an actual Studio change to export the human review handoff and scoped guide,
example and container artifacts. A bad guide link first stops the work; recorded feedback
opens a fresh revision with a fresh scoped Builder and QA approval. The revised candidate
makes all eight pre-QA specialists perform applicable checks. Independent QA runs the fixed
offline Docker profile on that same revision, followed by Reliability and Release. The
published CI artifact `studio-team-dogfood.json` records all 15 skill versions, result fingerprints,
the isolated snapshot, and the disposition. The Builder replay must reuse the same receipt.
The QA Docker profile and base image pins are unchanged, and the rehearsal does not release
the patch, grant permissions, or perform external model inference. Without a Docker CLI and
socket, use `--candidate-only` to verify the revision and pre-QA roles; the report explicitly
leaves QA, Reliability and Release unobserved.

### Task-scoped I/O boundary

Studio's Builder dispatch creates a host-side scope from the verified work order and child
contract. Its only grants are to obtain the approved local patch proposal and journal that
proposal for the same contract. A configured connection is only an available handler: it
does not grant search, read, send, memory retention, or notification. A background signal
is a hint to fetch a reference, not evidence or authority; coding has no mail grant.

The boundary checks an exact source, action and target before invoking the host handler.
Connector results stay behind task-local handles. A different task cannot reuse those handles,
and memory or notification sinks require separate grants even when collection was authorized.
Task exit clears the handles, and expiry is checked before and after a connector call. The
Builder's denial journal only retains task fingerprints and fixed labels, never alert content
or connector targets. Replay checks the scope again without invoking the adapter twice.

The regression uses fake connected Gmail, memory and notification handlers at the real
Builder dispatch boundary. It verifies that an urgent synthetic alert triggers none of them
and appears in neither the Builder request nor its journal. Studio does not connect live Gmail.
This is a boundary for trusted host integrations, not a sandbox for arbitrary adapter code.
New connectors must use it rather than passing credentials or unchecked payloads to workers.

### Author a fresh patch without a model

Use the local Builder for a tightly scoped edit to one existing top-level Python constant.
It supports replacing a pinned string, boolean, or non-negative integer with a distinct value
of the same type. It reads the exact approved Git blob, rejects stale values and ambiguous
assignments, parses the revised source without executing it, and generates the patch at
dispatch time. There is no model call, arbitrary command, or prewritten response file.

Scope the work order and child contract to the one file. Prepare an edit JSON containing
`path`, `name`, `previous`, and `replacement`, then run:

```bash
python orchestrator/studio_local_builder_cli.py packet.json order.json child.json edit.json \
  --repo /absolute/source --jobs-root /private/jobs --output /private/local-edit.json
```

Review the configuration. Set `AGENTS365_STUDIO_APPROVED_REPLAY` to the local edit file and
`AGENTS365_STUDIO_APPROVED_REPLAY_SHA256` to its reviewed pin. Studio labels the local option
**Author and stage approved edit**. It still binds the PRD and scope, runs specialist checks,
and requires separately approved isolated QA before human release review. A retry reuses the
recorded patch rather than authoring again. CI checks a real heading change in `studio_app.py`
and retains the fresh Builder and QA evidence next to the existing 15-role replay regression.
This tool is purpose-built for single constant edits, not general-purpose autonomous coding.

### Maya as the interim coding tool

`orchestrator/studio_maya_bridge.py request` writes a local request addressed to Maya
from an independently pinned work order and Builder contract. It includes the requirements
and exact approved source references, but no checkout paths, credentials, or raw source.
Maya receives the request via the local handoff and authors a patch. The `stage` command
requires a separate response pin, revalidates the current work order and request, then routes
the patch through scoped Builder staging and specialist checks. QA remains separately approved.
Use `--help` on the two commands for their exact arguments. This is a file-based bridge, not
an API that calls ChatGPT automatically. No provider credentials or paid calls are needed.
The CI rehearsal verifies the recorded Maya-authored patch bytes without another inference call.

From the localhost workbench, configure the repository and exact file scope, submit a project
brief, then click **Draft repository work order**. Review the work order and Builder scope and
click **Approve scope and create Maya request**. Download the request and hand it to Maya.
Select the returned local JSON file or paste its contents (not both). Enter the independently
reviewed SHA-256, then click
**Stage approved Maya response**. The workbench rechecks expiry and scope, screens and
previews the candidate, and keeps Independent QA and release approval separate. No shell
command or automatic upload to Maya is required in this workbench flow. An already configured
offline replay takes precedence; disable it to use the Maya handoff.

For restart recovery, set `AGENTS365_STUDIO_MAYA_OUTBOX` to an absolute, owner-owned
directory with permissions `0700` outside the source checkout, under a trusted local
parent. Use one directory per local operator. The optional outbox atomically stores
the order and approved request only, not a returned patch, QA result or credentials.
To continue in a new session, recreate the exact review packet from the same brief
and select **Resume saved Maya request**. Studio rejects changed or expired evidence;
it never refreshes the approval on its own. The response still requires a separately
reviewed digest. Files are not sent anywhere. Old request files are not automatically
deleted; remove them from your private outbox when no longer needed.


To keep several original project requests available after a restart, opt in to **Save the
non-sensitive brief to the local work queue** before approving each one. In a fresh localhost
session, open **Resume approved Maya work without retyping**, choose a saved request or enter
its exact SHA-256, and select **Resume by request SHA-256**. The queue shows only saved request
titles, IDs and deadlines, in creation order, for the configured repository and allowed paths.
Expired or invalid entries are reported; they cannot authorize work. If the dedicated queue
directory exceeds 100 records, use exact digests until old entries have been removed.

Selecting an entry does not start a worker. On explicit resume Studio rebuilds the review and
rechecks the unchanged checkout, exact file scope and original expiry. This does not approve a
response, restore QA, or extend an order. Previous direct-resume files still work by exact
digest; other legacy requests and revision briefs keep their existing resume path.

For an operator and coding tool sharing the same private local outbox, the tool can deposit the
returned response without opening the Studio UI:

```sh
python orchestrator/studio_maya_inbox.py --repo /path/to/Agents_365 \
  --outbox /absolute/private/outbox --request maya-request.json \
  --request-sha256 REQUEST_SHA256 --response maya-response.json
```

Deposit binds the response to the exact request and unchanged source, does not stage anything,
and reports the response digest as an identifier, not as approval. After independently reviewing
the response, select **Use response from private outbox**, enter the approved response SHA-256,
and click **Stage approved Maya response**. Do not also upload or paste a response. The Studio
reads just that exact file and rechecks the request and response before staging. Keep the outbox
private: deposited responses contain patch bytes. Remove old files when no longer needed.

To avoid sending a request file to a coding tool on the same local computer, click
**Publish approved Maya request to local outbox** after approving the request. Supply the
tool with the displayed request SHA-256. The UTC expiry shown beside it is the original
work order deadline. Publishing or resuming a request does not extend it:

```sh
python orchestrator/studio_maya_inbox.py --repo /path/to/Agents_365 \
  --outbox /absolute/private/outbox --request-sha256 REQUEST_SHA256 --fetch-request
```

Only the selected, current Builder request is printed. No private review, full brief, or
repository source is exported, and nothing scans the outbox or starts a worker. For the
response deposit command above, omit `--request` when using this published request.
Deleting the selected pickup file stops subsequent retrieval; response approval and expiry
remain separate. The original download and response upload/paste paths still work.

When the scope is one existing Python file, **Run a bounded local coding task** calls the
offline literal worker directly from Studio. Enter the constant name and both JSON
literals, then approve that exact edit. The worker reads the pinned Git blob, drafts one
same-type constant change, and deposits the response privately. No model, arbitrary
command, or candidate code runs. The resulting response digest identifies a draft, not
approval. Review it separately and use the same outbox staging and QA controls above.

After a restart, resume the same active request, then select **Recover saved local worker
draft**. Studio retrieves the existing draft evidence without running the worker again or
restoring staging approval. A repeat of the exact edit reuses the same saved draft; a
different edit requires a fresh work order. The original expiry and source checks still
apply. The private draft record contains patch bytes; remove old records when no longer needed.

### Queue a prerequisite

When saving a ticket to the private local queue, optionally enter an already saved
prerequisite's full request SHA-256. Both tickets must be from the same checkout
and allowed paths. A staged patch, a closed ticket, or a pasted QA result is not
completion. Studio records a private receipt only after the exact candidate passes
independent QA and reaches human release review. The receipt binds the saved ticket,
candidate, Builder receipt, test capsule, snapshot, and output digest.

A fresh session shows why a dependent ticket is blocked if a required receipt is
missing, unreadable, or mismatched. Entering its digest manually does not bypass the
check. When the prerequisite is verified, the next ticket can be resumed explicitly.
This does not start a worker, change the source, extend the work order, or authorize
staging or release. Use an owner-controlled outbox; these receipts are trusted local
controller state, not signatures or portable approvals.

### Stop non-converging local QA retries

With the private local outbox configured, a Maya candidate's approved QA run has
a durable attempt history. Studio does not retry automatically. The same failed
unittest cases twice, three failed check attempts in total, or two confirmed
pre-start Docker unavailability results stop further attempts for that approval.
When a failing test cannot be identified from the fixed runner, Studio compares
the exact output digest instead. The outbox keeps only the outcome and digests,
not logs or secrets. An interrupted attempt or unreadable receipt blocks retries
until investigated. A successful attempt is not rerun and its retry record is
never treated as QA or release approval.

### Add specialist checks from the staged diff

Studio derives a review route from the already verified staged paths and Git blobs,
not from intake labels or Builder claims. Python authorization paths require
security, code review and build-system evidence. Container files, dependency locks
and structured data also add path-specific checks. These requirements are additive:
the baseline checks still run. A missing result for a routed role on the exact blob
blocks independent QA; it does not expand the approved file scope.

For recognized Python authorization paths, Security also checks for changed or
removed denial guards before QA. This is a conservative static check, not an
authorization audit. Intended guard changes require explicit review rather than
silently passing the gate. No route or review result authorizes release.

### Review each acceptance criterion against the staged candidate

After independent QA reconciles the staged candidate, localhost Studio shows each
original acceptance criterion separately. A passing suite leaves a criterion
**No evidence supplied** until there is an operator-pinned check for that exact
requirement and candidate. This review is separate from technical readiness.

Use **Download staged acceptance template** to get the candidate, snapshot,
Builder receipt, QA capsule and QA output digests. Fill in the relevant CI
source, commit and observed checks; omit rows without evidence. Set
`AGENTS365_STAGED_ACCEPTANCE_RECORD` to the local record path and
`AGENTS365_STAGED_ACCEPTANCE_SHA256` to its independently retained SHA-256.
Studio checks that every row matches the approved requirement and live QA
binding; stale, edited or mismatched records apply no outcomes. The operator
vouches for the cited external CI because Studio does not fetch or run it here.
This screen does not confer acceptance or release authority.
