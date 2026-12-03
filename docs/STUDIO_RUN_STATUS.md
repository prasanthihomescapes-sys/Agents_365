# Inspect a local Studio job

On a trusted machine that holds the Studio run data, use the full `job_id`
from the review packet or local caller. Set `--root` to the Studio data root
under which the run is recorded. For browser submissions, use that session's
private child directory under the server's configured `AGENTS365_STUDIO_HOME`
parent (or under the system temporary directory if unset). Existing standalone
Studio callers still choose their own root. The CLI never starts or retries a job.

```sh
python orchestrator/studio_run_status.py --root /path/to/local/studio --job FULL_JOB_ID
```

The JSON contains only fixed status and reason codes, role labels, and whether
all known roles were verified. It excludes the brief, fixture contents,
outputs, operator identity, and raw failures. No workspace or database is
created by the command; it uses a read-only SQLite connection. The command is
not a web endpoint, tenant access control, or a readout of the ChatGPT Dot or
GitHub schedule. Only the local operator should supply the root.

| State | Meaning |
|---|---|
| `roles_verified` | All recorded roles passed re-verification for this job. This is not release authority. |
| `queued`, `running` | The next role is queued or has a current worker lease in this snapshot. |
| `interrupted` | A worker lease expired. This does not by itself authorize a retry. |
| `failed`, `blocked` | The orchestrator recorded a terminal outcome for the role. |
| `waiting_for_evidence` | The previous roles were sealed, but the next role was not recorded. This cannot distinguish idle from a failure without evidence. |
| `unverified`, `unverifiable` | A required receipt is missing, or the state cannot be validated. |
| `not_observed` | There is no recorded job database or role task. This is not proof that no work happened. |

The CLI exits 0 only for `roles_verified`, and 2 for every other outcome.
The query reuses the Studio role evidence checks against the same SQLite
snapshot. It does not validate the job against an externally retained
release receipt, and does not treat SQLite as a remotely attested source.


## Studio screen

Run `streamlit run studio_app.py --server.address 127.0.0.1` locally, then
submit the short form or run the fictional example. The **Run timeline** shows
the last role verified, the current checkpoint when known, and which roles
were verified. Use **Refresh status** to read a fresh snapshot without
resubmitting, retrying, or granting authority. If the evidence no longer
verifies, the review packet and its download are hidden.

The timeline shows only the latest submission made in the current browser
session. Identical briefs in separate sessions have separate local ledgers.
A fresh session does not browse other runs. This is session visibility for a
trusted local pilot, not tenant authentication or a persistent web login.
The app remains synchronous; it does not add a background worker or promise
live progress. Operators remain responsible for retaining and cleaning up
local records under their chosen storage directory.

## Review an interrupted job

Run the local status command with `--recovery` to include a read-only recovery
report. It reads the role prefix and attempt records from one SQLite snapshot.

```sh
python orchestrator/studio_run_status.py --root /path/to/local/studio --job FULL_JOB_ID --recovery
```

- **Observe:** an active lease or a never-claimed queue item is not a signal to
  start another copy.
- **Hold for missing or inconsistent evidence:** a job was not observed, the
  next task was not recorded, or the required plan and audit records do not
  verify. The report identifies what's missing instead of guessing.
- **Hold for reconciliation:** an expired lease or a recorded attempt without a
  verified seal requires review. The report lists verified operation phases
  only for the exact attempt and its matching frozen draft-only plan. A
  completion event does not prove a durable result or authorize a retry.
- **Manual review of an unsealed draft:** existing output checks pass, but the
  required seal is still missing. This report never creates or substitutes
  that seal.
- **Nothing to recover:** all recorded roles were verified. This is not release
  approval.

The report always denies retry, resume, dispatch and release authority. It
does not mutate tasks or receipts, read other jobs, or guarantee what happened
outside the local ledger. For unattended use, exit 2 means the run is not
verified complete; interpret the structured status rather than treating it as
proof of failure or permission to retry.
