# SEC-005: Google-free demo tester accounts (candidate)

Three owner-selected accounts (tester01, tester02, tester03) use separate generated
256-bit access codes. These are bearer credentials for fictional demo data only,
not human passwords, verified identities, tenant isolation or live permissions.
No Google project or database is needed for tester access.

## Private preparation and deployment

Run `python scripts/create_tester_pack.py --output PRIVATE_DIRECTORY tester01 tester02 tester03`
on the operator device. The directory must be outside this repository. The generator
refuses to overwrite either file. Keep its output private: Windows inherits the
chosen directory's access permissions; POSIX files are mode 0600.

- `agents365-testers.env` contains three disabled live/financial flags and
  `AGENTS365_TESTER_ACCOUNTS`, a compact JSON username-to-code-hash map. It contains
  no access codes. Do not convert generated codes to weak memorable passwords.
- `agents365-tester-access.txt` contains the private access codes; give each tester
  only their own entry through an owner-controlled channel. Never commit or log it.

The code must first pass independent review and be integrated into the approved
main release. Save the environment variables in Render with **Save only**, then use
the normal approved exact-SHA deployment procedure. Do not deploy this branch or
enable live flags. Old deployed code does not understand this variable.

With nonempty configuration, the login page requires a tester code or already
configured verified OIDC; anonymous entry is removed. Malformed configuration
denies tester login and does not reopen anonymous entry. With the variable absent,
the existing public fictional guest demo remains available intentionally.

## Enforcement and limits

Configuration is bounded to 20 accounts and 4096 characters; duplicate names and
malformed values are rejected. SHA-256 is domain-separated by username and code;
constant-time comparison verifies the generated random code. This design requires
high-entropy generated codes, not password-derived values.

Login admission is process-local: 30 attempts globally per five minutes, five per
server browser session and five per submitted account name; two simultaneous
global attempts, one per browser/account, at most 256 tracked identities. Failed
attempts count. Logout/new browsers do not reset account or global attempt limits.
Attackers can temporarily deny service by consuming limits; no per-IP or edge
protection is claimed. The same generic UI error covers incorrect codes, overload,
bad configuration and full session capacity.

At most 128 opaque sessions exist per process, expire after one hour, and are bound
to the server-generated browser session. Logout/re-login replaces tokens; config
changes and restart invalidate existing sessions. Only token hashes are stored in
the shared registry. No durable login cookies or database sessions are introduced.
The host rechecks the token before every demo run. All browser sessions of one
tester share the existing 12-per-minute/one-concurrent subject limit; deterministic
cache access remains subject to admission. Tester tokens cannot authorize live
runs even if live flags are mistakenly enabled. OIDC Principal and admin checks
are unchanged; tester names/emails never become Principals.

## Review and operating gates

F-17 (reviewer-reported P3): anonymous sessions are disposable, so users can consume
the shared budget through new browsers. Named testers improve account accounting,
but edge per-IP rate limiting and abuse handling remain open before production.
F-18 (reviewer-reported P3): counters/cache/login sessions remain per process; deploy
only one process and one instance for this demo. Multiple replicas need shared
admission/session design. Neither item is resolved by this candidate. The pasted
review findings are not a qualifying approving GitHub review.

PRs #8/#10 separately change hosted financial roles; PR #13 changes public output.
This branch preserves their heads and does not claim their changes are integrated.
Resolve overlap and obtain fresh cumulative CI/review before deployment. Removing
the tester variable reopens the public fictional guest demo; revoke access codes
by replacing the configuration, not by removing the gate. Keep live disabled.

Acceptance: unit tests cover invalid/unknown/cross-account credentials, rotation,
expiry, replay, logout, concurrent/rate/capacity bounds, no live/admin authority,
account-wide run limits and private pack generation. Interactive release smoke
covers incorrect/correct login, six fictional drafts, no live/admin controls,
logout and malformed configuration; all existing gates still run without skips.
