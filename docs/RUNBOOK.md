# Operations and maintenance runbook

## Local development
Install requirements from repo root in a clean Python 3.11 virtualenv. Run python scripts/release_check.py from root. See orchestrator/README.md for client CLI and isolated Docker setup. Public dashboard: streamlit run streamlit_app.py. Use only synthetic data in public demo and CI.

## Self-hosted Ollama dogfooding runner
Start Ollama on loopback (`127.0.0.1:11434`) and pull `qwen2.5:3b`. Cloud or remote model tags such as `qwen2.5:cloud` and `gpt-oss:120b-cloud` are rejected at every model entry point. Run from repo root with `--state-root` outside the repository working tree:
`python orchestrator/dogfood_runner.py --state-root /var/tmp/agents365-dogfood --model qwen2.5:3b --once`
For continuous background polling (fetching updates every 60s), omit `--once` and pass `--poll-seconds 60` (optionally `--ref HEAD` and `--github-repo prasanthihomescapes-sys/Agents_365`). Each run exercises all **15 Engineering Studio roles (`studio-v2`)** (`requirements`, `delivery`, `architecture`, `ux`, `data`, `infrastructure`, `network`, `security`, `build_systems`, `build`, `code_review`, `qa`, `docs`, `operations`, `release`) in `studio/state.db` alongside the 6 domain agents in `personal/state.db` and `business/state.db`, and writes timestamped HTML/Markdown review bundles plus `CHECKPOINTS_DRAFT.md` under `--state-root`. Every task remains in `review` state until the owner explicitly reviews it (`client_cli.py review` with `--accept` or `--no-accept` for domain agents). Never point `--state-root` inside the repository or feed real repo data into `orchestrator/dashboard.py`.

## Incident response
Record UTC timestamp, client/domain, agent and task/attempt identity, exact release SHA and symptoms. Disable impacted adapter through owner CLI, preserve logs, reject stale results. Do not clear audit history. Verify other adapters independently. Review affected outputs before reinstating; requalification automation and full lineage are pending. Do not treat manual enable as security certification.

## Release and rollback
Check CI for exact candidate SHA and review. Verify GitHub rulesets and Render deploy gate. Render dashboard is authoritative for live SHA. Compare deployment commit with approved commit, smoke UI, record evidence. If failure, keep or redeploy previous verified release using provider controls; do not overwrite data or silently skip checks. If schema changes, prepare backup and tested rollback migration before deployment.

## Private data
No customer data in public hosting. Separate client volume and domain database; encrypted storage and workload isolation required before real records. Never copy databases or secrets into Git or CI artifacts. Credential rotation, retention, backup/restore and disaster recovery must be validated for each real client.
