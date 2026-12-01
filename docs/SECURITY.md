# SEC-001: Security as policy — demo candidate

## Threat model and enforcement
Public source is not a credential store. Render secret files and environment hold OAuth and provider credentials. Browser and worker payloads cannot authorize live inference. Native Streamlit Google OIDC handles signature, audience, nonce and state; server policy accepts only logged-in, verified Google claims with a nonexpired token, stable subject and verified email. Admin requires privately configured exact email; optional subject pin. No password collection, role picker or URL-based admin. Guest/test is an explicit deterministic-only role, no identity claim. Verified users may request access; admin must explicitly approve even for their own request. Request binds Google subject and server-generated session ID. Pending maximum 15 minutes, approved maximum 5 minutes, one invocation only. Broker claims once on server, rechecks active permission before and after provider call. Revocation or expiry blocks further calls and discards output; a request already sent upstream cannot be recalled. Logout invalidates grants for that session. Credentials remain host-side; worker receives loopback capability only. Model text rendered as plain text; no unsafe HTML. Provider quota and free-only routing separately mandatory.

```mermaid
flowchart TD
  V[Visitor] --> L[Login screen]
  L --> T[Test user]
  T --> D[Deterministic demo only]
  L --> G[Google OIDC verified claims]
  G --> R[Live request bound to session and subject]
  R --> A{Verified super admin approves?}
  A -->|No| D
  A -->|Yes| P[One-use expiring policy grant]
  P --> B[Host inference broker checks grant]
  B --> M[LiteLLM and approved provider]
  M --> E[LangGraph validation and independent grade]
  X[Revoke / expire / logout] -.-> B
```

## Render setup (owner only, do not commit actual values)
In the linked inference environment group set AGENTS365_SUPER_ADMIN_EMAIL to the owner-designated verified Google email. Optional AGENTS365_SUPER_ADMIN_SUB pins the immutable Google account subject after securely verifying it. Leave live and quota flags at 0 until release and provider checks. Add a secret file named agents365-auth.toml (Render mounts at /etc/secrets/agents365-auth.toml). Create Google OAuth web application client with redirect URI https://agents365.onrender.com/oauth2callback. Configure consent screen/test users as appropriate. Use a strong random cookie secret generated on your own device. Do not expose tokens. Example structure (placeholders only):
```toml
[auth]
redirect_uri = "https://agents365.onrender.com/oauth2callback"
cookie_secret = "REPLACE_WITH_RANDOM_SECRET"
client_id = "REPLACE_WITH_GOOGLE_CLIENT_ID"
client_secret = "REPLACE_WITH_GOOGLE_CLIENT_SECRET"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
[auth.client_kwargs]
prompt = "login"
```

Save only until approved merge. No OAuth secret or designated admin identity is committed. Local developer may use ignored .streamlit/secrets.toml. Without valid auth setup the site offers guest mode only. Server errors hidden, CORS/XSRF enabled, static serving disabled.

## Audit and residual risk
UTC timestamps from platform logs; policy emits event, opaque request ID and truncated subject hash, no email or token. Approval store is process-local, bounded and volatile; restart denies previous grants. Logs are not tamper-evident durable audit. Single-instance demo only; durable transactional grants, global quotas, log retention, authentication revocation across sessions, workload OS isolation and secret-manager separation are required for production. Public guest workload remains susceptible to denial of service; rate limit at ingress before production. Provider/SDK dependency compromise and host access remain critical risks. Do not use real client data. Verify real OAuth login and one approved live run after independent review, then test guest denial, expiry, revocation, replay and logout against actual deployment. CI uses synthetic principals and mocked providers only.

References: https://docs.streamlit.io/develop/api-reference/user/st.login and https://render.com/docs/configure-environment-variables.

FIN-001 candidate additionally requires immutable admin subject pin, durable financial ledger and enabled ledger control. Missing store denies inference. Approval lifecycle is still volatile; ledger records approving identity at each reservation. See [financial policy](FINANCIAL_POLICY.md).

FIN-002 adds TLS-verified external PostgreSQL with separately scoped runtime and operator roles; hosted configuration pending. See [external ledger](POSTGRES_FINANCIAL_POLICY.md).

SEC-002 requires explicit authorization audit migration and a current durable claim before reservation. See [security audit](SECURITY_AUDIT.md).

SEC-003 adds bounded public-demo admission and immutable deterministic fixture
caching before worker/database creation. Verified-subject and server-session
limits supplement a global process cap; live grants and accounting are unchanged
and every live attempt bypasses the cache. This supersedes the absence of
application workload limits described above, not the remaining edge/OS isolation
requirements. See [resource protection](RESOURCE_PROTECTION.md).

SEC-005 adds optional generated demo access codes, never live/admin identities.
Only hashes belong in private configuration; codes are outside Git and logging.
Malformed nonempty configuration denies login. Token expiry, config rotation,
logout and restart revoke access; login and run admission are separately bounded.
See [tester accounts](TESTER_ACCOUNTS.md). F-17 (anonymous session reset/shared
budget starvation) and F-18 (per-process counters/cache) remain open for production;
single-process fictional demo only. Hash-only configuration is still private and
must not be bundled into public artifacts. Independent review remains required.

## AUTH-001 email identity boundary
Email/password and verification-code login uses managed Neon sessions, independently
revalidated on each rerun/execution. Only exact verified email + issuer + operator-pinned
user ID classifies the administrator. EmailIdentity remains outside live Principal,
so no email token can request/approve inference, including accidental live flags.
No provider role or first matching signup is trusted. See [contract](NEON_AUTH.md).
Passwords/codes are never logged or stored; signed provider cookies are host-memory
secrets. Endpoint/response/concurrency/rate/registry bounds fail closed. Provider
revocation/outage invalidates local access; logout is local-first and remote best effort.
Process-local/shared-quota limitations, provider direct-endpoint abuse and missing MFA
remain explicit. No real email ownership or end-to-end provider verification claimed.
