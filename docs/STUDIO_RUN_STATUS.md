# Inspect a local Studio job

On a trusted machine that holds the Studio run data, use the full `job_id`
from the review packet or local caller. Set `--root` to the Studio data root
under which the run is recorded (the same value as `AGENTS365_STUDIO_HOME`
when configured). The CLI never starts or retries a job.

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
