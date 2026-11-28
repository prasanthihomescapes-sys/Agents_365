# Checkpoints and evidence

| ID | UTC time / source | Commit / evidence | Assessment |
|---|---|---|---|
| CP-001 | 2026-11-28T03:48:48Z | [run 46104593113](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46104593113) | Syntax failure, not releasable |
| CP-002 | 2026-11-28T03:56:22Z | [run 46105156024](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46105156024), a2e85ce5523eb39d4faf56ff446adf8b4a0b42d7 | 19 orchestrator tests passed |
| CP-003 | 2026-11-28T03:56:15Z (commit time) | 874c37e4727ca754183ee0304bebd327aedaf109 | Development branch baseline; exact root README commit not separately CI-certified |
| CP-004 | 2026-11-28T03:32:52Z | Render deploy dep-dc54m36i0phs73ccuasg, commit 4d9c598c5aaf5a2e4f4f0c2607d994d47792b5a9 | Original meeting demo reported live; not v0.4 |

For each candidate record commit, run URL, test counts, dependency manifest, known limitations, approval, deploy ID, deployed SHA and rollback SHA. Never label pending as passed. CI artifact timestamps are authoritative; append records after inspection.

## CP-005 — 2026-11-28T03:59:43Z
[Run 46105380590](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46105380590), exact SHA 0236dbbb58b15941b1a7f0351ca1921bd22ebe9d. Job logs verified: 5 meeting tests + 19 orchestrator tests; preflight, CLI and interactive dashboard smoke passed; evidence artifact uploaded. Node20 deprecation warning remains. This is a branch checkpoint, not a production deployment.

## CP-006 — 2026-11-28T04:10:27Z (job evidence)
Candidate fdb920c6983a5165c430436b3f43ffe9f7c7f21a. [Full PR CI](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46106218246) verified 10 meeting + 19 orchestrator tests, all five release stages and no CI warning annotations in inspected logs. [Meeting PR CI](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46106218195) also passed. All four push/PR runs green. Not deployed. DX-001 documentation and check naming require fresh CI.

## CP-008 — 2026-11-28T04:25:36Z
INF-001 candidate 90843539c2b1ea52a9df427e7c83dd296fae01b9, [PR CI 46107387197](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46107387197): 10 meeting + 23 orchestrator tests and dashboard smoke passed. All four CI runs green. No live provider call or deployment. INF-002 requires new checks.

## CP-009 — 2026-11-28
INF-002 candidate bae1c91b73e2055ced14c3a6b1447547059c83fa: all four workflow runs completed successfully; [release CI](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46107643942). SEC-001 requires new checks. No merge or live provider verification.

## CP-010 — 2026-11-28T04:38:41Z
SEC-001 exact head 424d51091aa4cc7515374347279c97c440723021; [release gate 46108411041](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46108411041), 10 meeting + 33 orchestrator tests, all release stages passed; no warning/error annotations in inspected PR log. All four CI runs green. Owner authorizes proceeding; independent GitHub review remains outstanding. Live disabled pending security gates. AUD-001 on separate branch preserves candidate.

## CP-011 — 2026-11-28
AUD-001 exact commit 8696249b403ca26af9d094d1b1837006dfa1b5e8: both CI runs 46108777027 and 46108777089 successful. FIN-001 new branch, checks pending. PR #1/#2 heads preserved; Claude review requested by owner but not submitted.

## CP-012 — 2026-11-28T04:51:49Z
FIN-001 exact head 783d50622eb2a9ee819cf140d155d608c9ca4a7c: [release PR CI 46109366415](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46109366415), 10 meeting + 44 orchestrator tests and all release stages passed, no warning/error annotations. All four runs green; PR #3 marked ready. FIN-002 separate branch pending CI; no merge or deploy.

## CP-013 — 2026-11-28T05:40:54Z
FIN-002 exact head 177d4d4a54f19408d8e28a929cf96d9433efe12d, [release CI 46113107109](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46113107109): 6 PostgreSQL, 10 meeting, 44 orchestrator tests; all release stages passed; all four runs green. PR #4 ready for independent review. SEC-002 separate, CI pending.
