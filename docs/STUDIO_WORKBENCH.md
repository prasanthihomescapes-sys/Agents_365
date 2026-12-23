# Agents_365 Studio workbench

From a clean checkout with the project requirements installed:

```sh
python -m streamlit run studio_app.py --server.address 127.0.0.1
```

| Workflow | Input | What you get |
|---|---|---|
| Engineering review | A short, non-sensitive brief or the included coding fixture | A review packet and a verified run timeline. Switch on **Use LangGraph role routing** to use the actual Studio StateGraph under the same deterministic rules. |
| Meeting follow-up | One built-in fictional transcript | Verified draft minutes and a draft email. The real LangGraph workflow and the independent reference rubric must both pass before exports appear. |

The meeting path is a functional preview, not a transcript upload or a live
model feature. It cannot send email, schedule meetings, or write back to an
external application. No LangSmith trace is uploaded. The engineering review
accepts a brief but does not edit or release a real repository from this screen.
The views keep their outputs separate in each browser session. Changes to
the engineering timeline reflect the SQLite role receipts, not an autonomous
background worker.

## Build a runnable agent

Choose **Build an agent**, enter an agent name, audience, and repository, then
download the ZIP. Release Notes v1 includes its source, scope contract,
example evidence, tests, and the existing LangGraph planning receipt. This is
not an independent acceptance result. From the extracted directory, run
`python -m unittest -v` and `python agent.py example.json`. The sample is fictional;
use selected commits from your matching repository for a real draft. The agent
does not fetch data, call a model, merge, publish, or send. Other agent recipes
are not available in this version.

The portfolio [case study and CI instructions](PORTFOLIO_LANGGRAPH_LANGSMITH.md)
describe how both routes are evaluated. This workbench is local, not a
production deployment or multi-tenant service.

## Hand off an engineering review

After the engineering roles and their exact local receipts verify, the
**Build handoff** section shows the goal, scope constraints, acceptance
checklist, and what a human must decide next. **Download build handoff** exports
a structured JSON draft for a developer, with the packet digest and proposed
architecture, build and independent review notes.

A real brief has no approved repository, base commit or file list until a human
sets that scope separately. That brief's acceptance checks are explicitly
**not run**. The fictional invoice example reports its own fixture checks
separately; those checks cannot be counted as evidence for a real build. The
handoff is not an executable work order and cannot grant execution or release
authority. It is withheld when the reviewed packet does not match the exact
verified local receipts.

## Compare planned work with observed tests

The optional **Project test results** panel shows passed and failed checks
from a local operator-pinned record for the exact verified review packet.
The panel names the tested candidate commit and CI job. If a criterion has no
mapped result, it says **No evidence supplied**; a green job does not pass
every criterion. A missing, changed, or different packet's record is never
applied. The draft handoff, execution permissions, and release gates do not
change.

Before pinning a record, the operator independently checks the CI service's
run attempt, job, and candidate commit, reads the job log, and maps only
observed test outcomes to the review's criterion IDs. Record the SHA-256 of
the exact UTF-8 log inspected and keep that log with the operator's evidence.
The configured pin authenticates bytes against this operator decision; it
does not independently authenticate the CI issuer. Studio does not fetch the
URL or run test commands. Do not accept a digest delivered alongside an
unverified record as authority. Configure the record and digest on the
local server, not in the browser. No result is carried over to a new review.

For a working example, use the
[long-brief fix record](examples/studio-long-brief-acceptance.json), from the
[actual Orchestrator CI job](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/47245680212/job/144748232824)
on commit `13bf341cfb1bc07f5281a02f23bb074e65417f5e`. Start from the repo root:

```sh
export AGENTS365_ACCEPTANCE_RECORD=docs/examples/studio-long-brief-acceptance.json
export AGENTS365_ACCEPTANCE_SHA256=1a15d6fcf64ee0b4a22f129eb46650968f599e824bced94fa8115f928c78f585
python -m streamlit run studio_app.py --server.address 127.0.0.1
```

Re-enter the original brief exactly, with LangGraph role routing enabled:

- Title: Engineering Studio rejects valid long goals
- Type: Bug fix
- Goal: Fix the Engineering Studio intake-to-handoff mismatch. The form accepts up to 2000 characters for a goal, but the requirements analyst copies the entire goal into a summary with a smaller output limit. A valid brief can therefore stop midway with no build handoff. Preserve the full goal as the authoritative input, make the requirements summary a labeled-length preview, and test through the real form.
- Acceptance criteria, one per line:

  ```text
  The actual Studio form completes for valid 901 and 2000 character goals, using deterministic and LangGraph routing respectively.
  The original goal is preserved verbatim in the handoff and bound to the same 15 role receipts.
  Previously valid goals are unchanged, and handoff explicitly grants no execution or release authority.
  ```

- Constraints: Keep the existing payload and output schemas, checks, permissions, and browser session boundary.

The matched record supplies results for AC-01 and AC-02. It deliberately
does not claim the complete AC-03 result from that job.

## Download a decision summary

Under **Project test results**, **Download decision summary** saves a plain-text
snapshot you can hand to a reviewer. It includes the original scope, each
criterion's outcome, the exact packet digest, the tested candidate and linked CI
job when available, and what still needs checking. Failures and missing evidence
remain separate. An unverifiable record contributes no results. Fictional
examples and unverified review packets cannot make this download.

The text captures the current render, not a live decision record. Refresh the
Studio before exporting if evidence may have changed. Before making a decision,
the reviewer should recheck the exact candidate and source. Passing every test
does not grant execution or release approval; Studio does not send the summary.

## Draft a repository work order

For local Agents_365 development, an operator can enable the draft-only
**Repository work order** panel:

```sh
export AGENTS365_STUDIO_REPOSITORY=/absolute/path/to/a/clean/Agents_365/checkout
export AGENTS365_STUDIO_ALLOWED_PATHS=orchestrator/example.py,docs/example.md
python -m streamlit run studio_app.py --server.address 127.0.0.1
```

The operator chooses the checkout and exact file list, not the person
submitting the brief. Submit a non-fictional engineering review, then click
**Draft repository work order**. The download binds the verified packet to
the checkout's repository, exact commit and tree, allowed files, and a
30-minute expiry. It is compatible with the existing
[work-order](STUDIO_WORK_ORDERS.md) and
[builder handoff](STUDIO_BUILDER_HANDOFF.md) commands. It does not contain
the local checkout path or authorize work by itself.

Studio only reads local Git metadata. It withholds a draft when the
checkout is dirty or changed, the scope or review does not match, or the
draft has expired. Refresh status before review. A previously downloaded
file is a snapshot; the separate builder gate still revalidates the
current checkout and requires a human-held approval digest. Studio does
not stage code, execute a builder, run repository tests, or push.

The full role-planning flow is used, but its receipts remain planning
evidence. This step connects planning to a real scope; it does not prove
that all engineering agents execute their roles independently.

## Review the staged candidate

After the scoped builder or offline replay stages a patch, a local operator
can show it beside its exact engineering review. Retain the original work
order, exact review packet, and scoped staging output. With the separately
reviewed digests, create Studio's record in one local command:

```sh
python orchestrator/studio_candidate_preview.py packet.json order.json staged.json \
  --approved-order-digest '<reviewed work-order digest>' \
  --approved-receipt-digest '<reviewed staging receipt digest>' > candidate-review.json
```

The command prints the generated record's SHA-256 on standard error. Use the
JSON only if the command succeeds; a failed redirect can leave an empty file.
Set `AGENTS365_STUDIO_CANDIDATE_RECORD` to the absolute JSON path and
`AGENTS365_STUDIO_CANDIDATE_SHA256` to that digest after reviewing it.
Start Studio on localhost and open the matching real
brief. The **Staged candidate** panel shows the base, changed paths and the
current staged diff; it never exposes the local checkout path.

The view is read-only and limited to small, non-sensitive text diffs. It
rechecks the active work order and staged candidate on every render. A changed
record, dirty checkout, different brief, or expired order suppresses the
preview. Refresh before reviewing; the preview is a point-in-time result.
Studio does not run the candidate, write to source, grant approval or release
anything from this screen.

## Run an approved offline replay inside Studio

This is a **localhost-only, single-operator** workflow. An operator can set
up one approved job, open its engineering review, then click **Run approved
offline replay** and inspect the staged patch on the same screen. No second
command is needed to prepare or display the candidate review. This does
not enable live models, browser-supplied authorization, or candidate execution.

Before opening the workbench, retain the independently reviewed artifacts
from the [offline replay preparation](STUDIO_MODEL_REPLAY.md#use-the-local-command)
and verify the exact local response. Create a private JSON configuration:
`version` is `studio-approved-replay-v1`; `source_checkout`, `jobs_root` and
`response_file` are absolute local paths; `order`, `child` and `plan` are the
complete, reviewed JSON envelopes from the corresponding preparation commands;
`response_sha256` is the approved response file's exact SHA-256. Keep the
private jobs directory stable for replay protection. Set
`AGENTS365_STUDIO_APPROVED_REPLAY` to the configuration's absolute path and
`AGENTS365_STUDIO_APPROVED_REPLAY_SHA256` to the independently reviewed file
digest. Do not enable this setting on a shared or publicly reachable server.

Studio revalidates the exact brief, approval expiry, current clean source and
response bytes. Merely opening or refreshing the screen never stages a patch.
An explicit repeated click reuses the same staged candidate. Mismatch, drift
or expiry hides the action and stale preview. The browser does not publish or
deploy anything, grant approval, or run the staged code.

### Request changes on the staged patch

After inspecting the in-app replay, use **Request changes** to record what
the next revision needs. Studio saves the note against the exact work order,
review and staged receipt in the operator's private jobs directory. It shows
recent notes for that candidate while the evidence remains current. Repeating
the same note does not create another record. A different or stale candidate
cannot receive the old note.

A note is not an approval, authenticated sign-off, new work order, or a builder
instruction. Nothing runs or sends automatically. Use only non-sensitive
notes and keep the private jobs directory under the operator's control.

### Prepare a revision draft

Choose one saved note in **Choose feedback for a revision draft**. Studio
shows the proposed change beside the original acceptance criteria and
constraints. **Download revision draft** saves a point-in-time JSON brief.
The brief records which review packet, candidate, staging receipt, work order
and feedback note it came from, with a separate digest for the draft itself.
A missing note, changed candidate, or expired work order prevents a new export.

Use the draft to decide the next scope. It does not change the original
requirements, create a work order, start a build, or carry over approval.
Review the requirements and authorize a fresh work order separately before
a builder can run. An already downloaded draft is historical, not authorization.

### Open a fresh revision intake

After selecting the verified note, check **Open fresh revision intake**.
Studio pre-fills the editable form with the original requirements. The review
note stays separate; it changes the next PRD only if you adopt it by editing
the form. Opening the form does not start planning.

Choose **Create revision review packet** to start a separate planning-only
review. Studio rechecks the source at submission and binds the exact source
review, candidate, feedback, and revision brief digests to the new packet.
Missing, changed, or expired evidence prevents submission. The new packet
never inherits the earlier work order, credentials, or execution approval.

### Export evidence for a two-cycle review

In the same local operator session, create the fresh revision review and stage
its patch with a separately approved offline replay. **Download revision
review evidence** appears beside that staged revision. It links both review
packets, work orders and staging receipt fingerprints to the exact feedback
and revision draft. It includes no filesystem paths, patch text, requirements,
or feedback text. If either cycle cannot be matched, Studio withholds the
export. The prior cycle is recorded when the revision is submitted; a new
browser session cannot reconstruct that witness. Export before leaving.

Keep the SHA-256 shown in Studio separately from the JSON. A second operator
can verify the exported references without access to the original workspace:

```sh
python orchestrator/studio_revision_evidence.py agents365-revision-evidence.json \
  --expected-digest '<separately retained digest>'
```

The verifier checks the package and cross-cycle links. It does not recheck
the patches, authenticate a signer, evaluate candidate behavior, or grant
any approval. A valid file is historical review evidence only.

### Run independent QA on the Builder's patch

After the offline Builder stages a patch, prepare a separately approved
`studio-unit` capsule using the [isolated verifier workflow](STUDIO_VERIFICATION_RUNNER.md).
The operator must review the staged candidate and retain the capsule SHA-256
separately. Set the absolute capsule-envelope path in
`AGENTS365_STUDIO_QA_CAPSULE` and the retained digest in
`AGENTS365_STUDIO_QA_CAPSULE_SHA256` on the trusted localhost server.

With the same staged candidate visible, select **Run independent QA**.
Studio runs the fixed test suite in the configured local Docker image. It
doesn't use a model, accept commands from the brief, or run candidate code on
the host if Docker is unavailable. No tests start on page load. The result
appears beside the patch and can be downloaded; it binds the Builder receipt,
candidate, capsule, and observed test output fingerprint. A failed suite is
not a pass. A changed or expired approval withholds both the action and its
old result. Studio does not merge, deploy, or grant release approval.

### Release Readiness v1

In **Build an agent**, choose **Release Readiness v1**. It applies the Agents_365
workflow checklist to local JSON records for an exact repository and commit.
It reports missing, wrong-commit, pending, or unsuccessful checks and retains
source run links. Even a complete set of reported passes still requires a human
to verify the linked records, check independent evidence and decide on release.
No credentials, network calls, provider spend, or release actions are used.

CLI users can select `--recipe release-readiness@1` on the existing export
command. Release Notes remains the default when the option is omitted.

### Release Review v1

Choose **Release Review v1** (CLI: `--recipe release-review@1`) to package both
offline skills together. Supply one repository and candidate commit, CI run
records, a milestone, and selected changes that include that exact candidate.
The package runs Readiness first. Missing, stale, pending, or unsuccessful CI
evidence stops Notes and produces a blocked report. If the selected changes do
not include the candidate, no draft is returned. Otherwise the report contains
both the CI assessment and a Markdown draft for one human review, with input
and draft hashes. Source links are for human provenance checks, not independently
verified by the package. This never approves or publishes a release.

The Release Review ZIP also contains `decision.py`. After reading the JSON report,
retain its SHA-256 and use the command in the exported README to record an
acknowledgement or request changes. The tool reproduces the report from the
exact input and contract before emitting a receipt. A blocked report can only
receive a request for changes. The receipt is unsigned, records a self-declared
reviewer, and does not authorize a release or mutate Studio policy.

### Run Release Review in Studio

Choose **Release Review**, set the exact `owner/name` scope, and paste the local
evidence JSON. A downloadable template shows the expected shape. Studio uses
the same deterministic recipe and LangGraph planning gate as the portable ZIP.
It displays the check states and notes, if available. Download the evidence
bundle for the exact input, contract, report, and planning receipt. Record
unsigned feedback in the same view and download its receipt separately.
Editing the scope or evidence clears the old report and feedback from the view.
This screen does not fetch live evidence, verify reviewer identity, or grant release.

To hand off the review, download its evidence ZIP and keep the displayed
report SHA-256 separately. The next reviewer chooses **Open a bundle**, enters
the exact repository scope and retained report digest, and selects the ZIP.
Studio reproduces the report from the supplied input, rejects scope or digest
mismatches, and creates a fresh planning receipt. The included receipt is not
trusted or imported. A matching digest proves byte identity, not reviewer identity
or independently verified CI.

## Product checkpoints

A checkpoint records what was verified. It is never an approval token or a
substitute for the next checkpoint.

| Sequence | Delivery | Acceptance checkpoint |
|---|---|---|
| 1. Requirements and planning | Submit the short brief, then download its **Intake checkpoint**. | The submitted requirements digest matches the verified 15-role ledger; missing prerequisites remain explicit. |
| 2. Coding proposal | Supply an operator-reviewed reply or run the offline literal adapter under a separately approved, scoped local work ticket. | The resulting proposal binds the exact approved request, route and candidate patch. Replay must not duplicate work; a proposal cannot authorize staging. |
| 3. Independent delivery review | Run the 15-role Studio workflow and check the delivery evidence. | Candidate, QA and observed role receipts must match. Missing checks or a different revision block delivery; a pass is ready for human review, not release. |

Subsequent stages are gated separately: use the Studio to produce a
business-specific agent team and demonstrate one complete synthetic workflow;
then validate tenant isolation, live credentials, spend controls and operational
rollback in an approved environment. A passing local workflow does not show
that those stages have passed.

### One-brief evidence in CI

The Studio team CI report includes `offline_worker_ticket.single_brief_lineage`.
It follows one approved synthetic brief on the pinned checkout through the
actual LangGraph intake, the versioned offline literal adapter, separately
pinned staging, and Docker QA for the exact staged candidate. The final report
binds the original requirements, queued response, candidate, QA snapshot and
ticket review proof. The proposal and review artifacts do not confer approval.
Candidate-only rehearsal declares Docker and review evidence missing; the full
run also checks that evidence for a different candidate cannot pass. This is
an offline self-build proof, not a production release or an application-agent
team demo.

## Build a three-agent campaign team

Under **Build an agent**, choose **Campaign Brief Team v1**. Enter your team
name, audience, repository label, tenant ID, campaign ID, and at least two
required sections. This exports a runnable ZIP with a scoped contract and
fictional starting records. The same 15-role Studio planning gate verifies
the build brief. The exported application runs three versioned local skills
in its own LangGraph workflow:

1. Evidence: reads the selected JSON or CSV snapshot once and admits only the
   requested sections with matching repository, tenant and campaign scope.
2. Draft: builds a brief using those exact values and source/version receipts.
3. Review: rejects unsupported values or missing source evidence. If evidence
   is available but the first draft is incomplete, it asks for one repair,
   then stops with either a draft for human review or a blocked result.

Run the ZIP outside the repository with the listed dependencies installed:
`python -m unittest -v`, then `python agent.py example.json`. Replace the
example values and citations only with records you explicitly intend to
provide. For a local spreadsheet export, use the UTF-8 `example.csv` header
and run `python agent.py your-export.csv --source-format csv`. Select the
format explicitly; there is no fallback. Every CSV row must match the
contract, even when the row is not requested in the brief. Both adapters
produce the same citations for equivalent records; receipts identify the
adapter and exact input bytes. The output is JSON; it never sends or
publishes a campaign.
The local scope check is a data boundary for this fixture, not authentication
or production tenant isolation. Supplied records are not independently
authenticated. LangSmith tracing is disabled. The Studio planning receipt
does not certify runtime QA; the separate CI package test runs the actual
export and checks missing evidence and mixed-tenant inputs.

### Review a campaign brief in Studio

In **Build an agent**, build **Campaign Brief Team v1** and open **Review
campaign brief** below the ZIP download. Choose the bundled example or a
local JSON or CSV file, then select **Prepare campaign brief**. Studio
displays the cited draft and its digest. Pick a feedback decision, enter your
name and reason, and download the unsigned receipt. Changing the source,
format, or build clears the draft and feedback. Leaving the workflow also
clears them. The upload option requires Studio to bind to localhost; use
only fictional or non-sensitive records in this pilot.

### Reopen a review across local sessions

After preparing a brief, select **Save review for another session** and keep
the displayed **Review file SHA-256** separately. The review file contains the
original source evidence, so keep it local and use only non-sensitive records.
In a fresh localhost Workbench session, select **Reopen Campaign Review**,
choose the file, paste the retained digest, and select **Verify and reopen
review**. Studio validates the original contract and reproduces the exact
draft before showing it. You do not need to rebuild the agent. Past feedback
is not imported; unsigned receipts remain separate. Nothing is approved.

### Record campaign feedback from a ZIP

Save the exact output of the agent as `campaign-brief.json` and retain its
SHA-256 digest when reviewing it. Then record feedback using the same input
snapshot and format:

```sh
python decision.py --input example.csv --source-format csv \
  --report campaign-brief.json --report-sha256 YOUR_RETAINED_DIGEST \
  --reviewer "Reviewer Name" --decision request_changes --reason "Clarify the offer."
```

Use `acknowledge` to record that a draft was reviewed, not to approve release.
The tool reruns the local workflow and refuses edited reports, changed inputs,
or blocked drafts. Repeating the same feedback produces the same receipt;
the receipt is unsigned, the reviewer name is self-declared, and nothing is
sent, published, or approved.

For a complete intake-to-second-session walkthrough and acceptance evidence,
see the [local operator pilot](STUDIO_OPERATOR_PILOT.md).

### Meeting Follow-up Team

In **Build an agent**, pick **Meeting Follow-up Team v1** and enter the
repository, tenant and meeting IDs. Download the ZIP and extract it into a
fresh directory with its listed dependencies already installed. Run
`python -m unittest -v` and `python agent.py example.json`. The JSON output
is a local action-list draft, not an email or calendar action.

Copy the input example, keep its scope intact, and supply your own structured
notes. Each line is `ACTION | item ID | owner | YYYY-MM-DD | task`. To amend
an earlier item (including a deadline), use `AMEND` and the same ID with
the full corrected action. The result has one current action and exact source
lines for its history. Unknown lines, bad or missing dates, duplicate action
IDs, and amendments without an earlier action are explicit blockers. An empty
meeting is blocked, not a pass. This recipe does not interpret free-form
transcripts, use a model, send anything, or verify whether the source is true.

To run it without a terminal after building it, start Studio bound to localhost
(`streamlit run studio_app.py --server.address 127.0.0.1`). Under **Draft meeting
actions**, paste structured notes and click **Prepare meeting actions**. Review
the source lines and download the draft and its exact input separately. Either
a change to the notes or a change to the build invalidates the displayed draft.
The input and report both contain source text; keep them private. This mode is
not available on a publicly bound Studio.

Alternatively choose **Use action-entry form**. Save a new action by entering an
ID, owner, due date, and details. To revise an entry, choose **Correct an action**
and use the same ID. The draft uses only saved entries, retains the original
and corrected lines, and never takes action outside Studio. **Remove last
entry** undoes the last saved entry. Entries are local to the current Studio
session and build; download the exact input if you need to keep them.

After reviewing a successful draft, select IDs in **Draft handoff CSV** and
download only the chosen actions. No actions are selected by default. The CSV
includes the meeting scope, source line numbers and input hash. Every row is
marked draft; nothing is sent to a spreadsheet, task tracker, or calendar.
The CSV quotes formula-like text as text; the JSON draft retains the exact values.
