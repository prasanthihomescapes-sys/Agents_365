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

## CP-014 — 2026-11-28T08:49Z–09:02Z verification
GitHub read-only recheck: PRs #1–#5 open, non-draft, unmerged; all exact-head
push/PR workflow runs successful; no submitted reviews on any of the five PRs.
Release job logs inspected, not only workflow badges:

| PR | Preserved head SHA | Release PR run | Meeting PR run | Tests in release log |
|---|---|---|---|---|
| 1 | d85653eedb607898c36d17735a2ce7036c38d349 | 46106768454 | 46106768414 | 10 meeting + 19 orchestrator |
| 2 | 424d51091aa4cc7515374347279c97c440723021 | 46108411041 | 46108410988 | 10 + 33 |
| 3 | 783d50622eb2a9ee819cf140d155d608c9ca4a7c | 46109366415 | 46109366449 | 10 + 44 |
| 4 | 177d4d4a54f19408d8e28a929cf96d9433efe12d | 46113107109 | 46113107119 | 10 + 44 + 6 PostgreSQL |
| 5 | 6609a7c870def8ef5a777040a8ed1839ac292d36 | 46124080788 | 46124080775 | 10 + 50 + 7 PostgreSQL |

Run URLs use `https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/`
plus the run ID. Dinnu251 permission API returns `read`; no qualifying independent
approval exists. Ruleset 28279666 is active on main: one approval, stale-review
dismissal, last-push approval, resolved review threads, strict required checks
`Agents365 release gate` and `Agents365 meeting regression` from app 15368, no
bypass actors; current user cannot bypass. Permissions/rules were not changed.

Owner confirmed Render workspace tea-dc54l7m1egvs73aijp90 for read-only checks.
Service srv-dc54m2ei0phs73ccu8j0 (`agents365`) targets only this repository/main,
free instance, one instance, PR previews off, auto-deploy trigger `checksPass`.
Latest deploy dep-dc556461egvs73akd9c0 is `live` on main
874c37e4727ca754183ee0304bebd327aedaf109, finished 2026-11-28T04:07:02Z.
Public `/_stcore/health` returned 200 `ok`. This is health/deployment evidence, not
candidate UI verification or proof of private environment settings. No secrets,
environment values or runtime logs were read; no Render mutation occurred.

SEC-003 branch `feature/public-demo-resource-protection` starts at the preserved
PR #5 SHA. Scope recorded before implementation. Fresh candidate CI and independent
review remain pending; previous review boundaries and main remain unchanged.

## CP-015 — 2026-11-28T09:08Z — exact-head evidence and local limitation
Inspected push-job release evidence (which checks out the actual head) separately
from PR evidence (which checks out GitHub's synthetic merge commit):

| PR | Exact-head release run | Tested PR merge SHA |
|---|---|---|
| 1 | 46107306151 | 89e888a6e81ba8c341149ba26e6ea1696d33338d |
| 2 | 46108769169 | 1cb2c5aef3db76ce35c027835216d64e48444496 |
| 3 | 46112315314 | dc3ffd61fdeb8aac5566d0afeecc6a2bbed2440b |
| 4 | 46123999300 | 0f495ed6e479d55bae33b360d467fe1d8d060c6b |
| 5 | 46124065399 | 159bec5c5eadd6c2a8673f5764ae820b6feef244 |

Each push evidence `commit` equals its preserved head in CP-014 and all five
release stages passed; test counts match CP-014. Both required job names and
successful conclusions verified for each PR's head.

Local SEC-003 working-tree validation used a fresh Windows Python 3.12.14 venv
with the repository requirements (CI remains Linux Python 3.11). Whitespace,
compilation, dependency check, 10 meeting tests and 13 focused admission/cache
tests passed. The full release attempt at 09:03:55Z–09:04:26Z failed in the
71-test orchestrator suite: 4 failures and 21 errors, no skips; CLI/dashboard
stages were not reached. POSIX ledger mode enforcement rejects Windows files;
SQLite cleanup hits Windows file locking; executive fixture execution encounters
UnicodeDecodeError. The new real-fixture regression exposes the same failure.
Untouched PR #5 was exported separately and reproduced all 9 financial test
errors and 3 domain subtest failures on this machine. No permission check,
regression or skip gate was weakened; Windows support is a separate follow-up.
The local evidence labels the baseline HEAD with uncommitted changes, not a
certified candidate. Release evidence now includes `worktree_dirty` to make this
distinction explicit. New Linux exact-head/PR CI is required before any pass claim.

## CP-016 — 2026-11-28T09:50:24Z — SEC-003 implementation verified
Draft [PR #6](https://github.com/prasanthihomescapes-sys/Agents_365/pull/6) is stacked
on PR #5 at 6609a7c870def8ef5a777040a8ed1839ac292d36. Implementation commit
868dfa30399659fce122bd93c80fdf22c76090b0, tree
c92a2a985305ff0b0b646b0a0690d52e0d1096a1; published tree matched local Git index.

- [Exact-head release run 46132043268](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46132043268), job 140939122491: success; evidence commit 868dfa30399659fce122bd93c80fdf22c76090b0, worktree_dirty false; release completed 09:48:20Z.
- [PR release run 46132070557](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46132070557), job 140939206996: success; tested merge commit 206b3b306197b275ae83ddf6aefdd7ae71779b91, worktree_dirty false; release completed 09:49:52Z.
- Meeting workflows 46132043274 (push) and 46132070554 (PR): success.
- Both release logs: 7 real disposable PostgreSQL tests, 10 meeting tests, 71 orchestrator tests = 88 tests passed, including 21 new resource/service regressions; no skipped tests. Preflight/compilation/dependency check, CLI lifecycle and interactive dashboard login/six-agent/cache/overload/disabled-control stages all passed.
- Dependency inventory and timestamped release JSON uploaded. Push artifact 15258083164 (`release-evidence-46132043268-1`), digest `sha256:38d0e86b4f9ea6c5eaf45f82359899a2ac57d9936fb65e7aaec34f66a5924ec9` verified through the artifact API. Python 3.11 Linux CI is the release evidence; local Windows limitations remain CP-015.
- Logs retain upstream Node `punycode` deprecation warnings and Streamlit AppTest bare-context warning; disposable PostgreSQL initdb reports local trust setup. These are not silently suppressed or represented as warning-free CI.

No independent review, merge or deploy occurred. PRs #1–#5 remain preserved.
This evidence-only checkpoint update requires fresh CI on its own resulting SHA;
the final head/merge evidence and remaining gates are maintained in PR #6's body
without further code changes. Keep draft and live disabled pending actual review
and all deployment, provider, identity and resource-isolation release gates.

## CP-SEC005-PREP — 2026-12-01
Resumed unchanged PR #6 head c9b7f2a7d3dc904429e44afe83c2fa70015d8e18 on isolated
feature/demo-tester-accounts. Remote inspection found PR #1 closed and newer PRs
#7–#14; none are modified here. SEC-004A/B names already assigned; this candidate
uses SEC-005. User selected three demo accounts and Neon Free, then requested
owner-run database setup. Render creation returned INVALID_ARGUMENT; subsequent
list confirmed no PostgreSQL instance. No paid resource, hosted migration or live
activation occurred. Reviewer-provided F-17/F-18 remain P3 production gates, not
formal approval. Twelve tester unit tests pass locally with workspace temp storage;
first invocation used the wrong import cwd, then the restricted OS temp path failed;
correct cwd and an outside-checkout writable temp directory resolved both. No test
was skipped or weakened. Linux full release/real PostgreSQL/exact-SHA CI is pending
publication and must be recorded before any promotion. Local Windows baseline
limitations remain CP-015; do not claim a full Windows release pass.

## CP-SEC005-CI — 2026-12-01T09:27:50Z
Implementation c673a3955df1d31912843a139207d7bb6ea14f27, tree
1dff8cc35d0fbd84a38945d495f1468d29cb0f91, published as draft PR #15 on PR #6.
Published tree exactly matched the local staged tree. Full Linux Python 3.11 CI:

- Push release 46616367862 / job 142534406810: success, exact implementation SHA,
  clean worktree, finished 09:27:19Z.
- PR release 46616389629 / job 142534480878: success, tested synthetic merge
  f07a139b97d4bc034c57820f598a94bde9947e66, clean worktree, finished 09:27:48Z.
- Meeting push 46616368007 and PR 46616390038: both success.
- Each release: 83 orchestrator + 10 meeting + 7 disposable PostgreSQL tests = 100,
  no skips. Preflight, dependency check, CLI six-agent lifecycle and interactive
  guest/cache/overload/disabled-agent/tester login/logout/no-live/malformed-config
  smoke all passed.
- Push artifact 15471815134, digest
  sha256:a3b74c83b22478fe011cc062a94c12f9cbdc4d0b537eace5d25516b4ee5ee17a;
  PR artifact 15470088002, digest
  sha256:4ce179fc036af8477da207d0e4fba66e7ea4ec39176c151a22ba80950f3c3f27.
- Upstream Node punycode and Streamlit bare-context warnings remain visible;
  no warning suppression or full-Windows-pass claim. Local Git network fetch
  failed (getaddrinfo thread); GitHub connector publication and tree equality
  supplied exact source evidence instead.

Private tester files and Neon owner-run instructions were generated outside Git.
No hosted database, migration, deployed tester login, live activation or merge is
claimed. F-17/F-18, independent approval, later PR integration and hosted checks
remain gates. This checkpoint-only commit needs fresh CI; final head and PR merge
SHA evidence belongs in PR #15's body and the local verification JSON to avoid
an endless evidence-commit cycle.

## AUTH-001 implementation checkpoint — 2026-12-01
Baseline cef890e188e8bc39112c26bbe21b01d22315af31 (PR #15), preserved. Candidate
feature/neon-email-admin adds Google-free email identity, not live authority.
20 local negative/contract tests passed on Python 3.12. Local AppTest could not start:
Windows asyncio socketpair blocked before app execution; a 25-second diagnostic
watchdog confirmed that stack. Do not weaken UI checks; full Linux CI remains required.
Public provider OpenAPI fetch unavailable from local DNS/web tools; actual hosted
signup/delivery/verification/login/revocation/TLS are not claimed by mocked tests.
Isolated Neon Free review branch, OTP required, revoke-on-reset, signup closed;
no main schema/Render/credential/account/email mutations. Exact CI recorded after push.

### AUTH-001 first CI and baseline recheck
Owner explicitly requested checking the previous successful run before another CI.
Reverified unchanged PR #15 head cef890e188e8bc39112c26bbe21b01d22315af31:
push release 46617205691 and PR release 46617215140 passed 100 tests (7 PostgreSQL,
10 meeting, 83 orchestrator), all five stages and clean checkout. PR tested merge
2da1bb3dbf06180131cc0c9ec6cb57a0cb979923; meeting runs 46617207178/46617215234 green.
AUTH-001 a63a88ff4c2e32d9897d421a4eec059c3676a49e failed push 46626467838 and PR
46626477792 (merge 9663b5288cb7bf7df25db7cdc976d143667a81c0) in new dashboard smoke,
after unit/PG/CLI checks passed. Pin rotation removed results/grades while retaining
edition, so reauthentication skipped initialization and raised KeyError. Fix makes
initialization depend on all required state keys, not edition alone; original failing
pin-change/relogin flow retained and explicitly asserts empty results/grades.
No test weakened, baseline head changed or failed run called successful.
