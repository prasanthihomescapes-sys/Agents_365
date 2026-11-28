# Checkpoints and evidence

| ID | UTC time / source | Commit / evidence | Assessment |
|---|---|---|---|
| CP-001 | 2026-11-28T03:48:48Z | [run 46104593113](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46104593113) | Syntax failure, not releasable |
| CP-002 | 2026-11-28T03:56:22Z | [run 46105156024](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46105156024), a2e85ce5523eb39d4faf56ff446adf8b4a0b42d7 | 19 orchestrator tests passed |
| CP-003 | 2026-11-28T03:56:15Z (commit time) | 874c37e4727ca754183ee0304bebd327aedaf109 | Development branch baseline; exact root README commit not separately CI-certified |
| CP-004 | 2026-11-28T03:32:52Z | Render deploy dep-dc54m36i0phs73ccuasg, commit 4d9c598c5aaf5a2e4f4f0c2607d994d47792b5a9 | Original meeting demo reported live; not v0.4 |

For each candidate record commit, run URL, test counts, dependency manifest, known limitations, approval, deploy ID, deployed SHA and rollback SHA. Never label pending as passed. CI artifact timestamps are authoritative; append records after inspection.
