# Main branch release protection — owner import

Import [main-ruleset.json](main-ruleset.json) using repository Settings → Rules → Rulesets → New ruleset → Import a ruleset. On mobile use desktop site if necessary. This file is a proposed ruleset, not a record of an installed rule. Before clicking Create, confirm both exact check names report green on PR #1: Agents365 release gate and Agents365 meeting regression (source GitHub Actions, integration ID 15368). Both workflows now run on every push and pull request, including documentation changes. Do not import before these renamed checks are registered.

Scope: refs/heads/main only; active; no bypass actors; prevent deletion and force pushes; PR required; one independent approval, stale approvals dismissed, latest reviewable push must be approved by someone else, conversations resolved; both CI checks required and branch up to date. No CODEOWNERS requirement because no CODEOWNERS exists. This is deliberately strict: if only one GitHub identity has write access, invite a trusted second reviewer with write access before activating. PR authors cannot approve their own PR. Do not silently remove review requirements to unblock a release.

The GitHub integration cannot administer rulesets. Owner imports and verifies the saved configuration. Render checksPass is already configured; the owner still verifies the live SHA and smoke test after approved merge. Keep a rollback SHA. No merge until independent review and required checks pass.

Official reference: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/managing-rulesets-for-a-repository
