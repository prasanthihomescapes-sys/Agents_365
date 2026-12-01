# Operations and maintenance runbook

## Local development
Install requirements from repo root in a clean Python 3.11 virtualenv. Run python scripts/release_check.py from root. See orchestrator/README.md for client CLI and isolated Docker setup. Public dashboard: streamlit run streamlit_app.py. Use only synthetic data in public demo and CI.

## Incident response
Record UTC timestamp, client/domain, agent and task/attempt identity, exact release SHA and symptoms. Disable impacted adapter through owner CLI, preserve logs, reject stale results. Do not clear audit history. Verify other adapters independently. Review affected outputs before reinstating; requalification automation and full lineage are pending. Do not treat manual enable as security certification.

## Release and rollback
Check CI for exact candidate SHA and review. Verify GitHub rulesets and Render deploy gate. Render dashboard is authoritative for live SHA. Compare deployment commit with approved commit, smoke UI, record evidence. If failure, keep or redeploy previous verified release using provider controls; do not overwrite data or silently skip checks. If schema changes, prepare backup and tested rollback migration before deployment.

## Private data
No customer data in public hosting. Separate client volume and domain database; encrypted storage and workload isolation required before real records. Never copy databases or secrets into Git or CI artifacts. Credential rotation, retention, backup/restore and disaster recovery must be validated for each real client.

## Public demo overload (SEC-003 candidate)
The UI reports retry seconds and retains clearly labelled last-completed output;
do not poll automatically or restart to reset quotas. Normal cache hits are
labelled fictional reused results. Inspect exact release SHA, instance/process
count and whether the affected workload used the dashboard service. One process
admits two runs and 30 requests per minute, with stricter session/subject bounds;
see [resource protection](RESOURCE_PROTECTION.md). No cache stores live results.
Do not expose CLI/legacy apps as alternate public routes. Network-level flood,
memory exhaustion outside admitted work or multiple processes need separate
edge/OS/shared admission controls. Changing limits requires reviewed code and CI.

## Tester access and owner-run Neon preparation
Follow [tester setup](TESTER_ACCOUNTS.md). Prepare codes privately, review/integrate
the candidate, save Render values without deploying, then follow approved release
gates. Login errors can also indicate rate/capacity/config issues; do not log codes.
Replacing hashes revokes sessions; deleting the variable reopens public guest mode.
Neon Free was selected; owner requested setup instructions to run themselves.
Use a dedicated Agents_365 project, no paid upgrade, ordinary SQL runtime and
approver roles separate from owner, direct verified TLS, and actual backup/restore
validation. Existing PR #8/#10 migrations are separate unmerged candidates; never
run the old hosted bootstrap blindly. Keep all live/confirmation flags zero and
ledger disabled until exact reviewed integration and all operational gates pass.

## AUTH-001 email administrator setup
Use [Neon login](NEON_AUTH.md) for exact variables, supervised enrollment, email
verification and operator user-ID pinning. The owner-designated email is already
in the local environment pack; do not substitute that email for a verified subject.
Keep signup closed outside setup, no passwords/codes in chat or Git, and all live flags
zero. Full reload/restart needs a new sign-in. On provider outage local access ends;
check public status and settings without dumping cookies or response bodies.
No Render change or database migration follows automatically from login preparation.
