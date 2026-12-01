# AUTH-001: Google-free administrator sign-in (candidate)

The owner-designated administrator email is already in the private Render pack.
Account verification is separate from selecting that person. A typed email,
provider admin role or unverified matching account never grants app admin status.

## Identity and authority
Streamlit uses managed Better Auth REST email/password and verification-code APIs.
No new dependency, Google project, OAuth client, password store or mailer is added.
Credentials pass through password widgets and HTTPS only, never URLs/logs/files.
Provider cookies remain in bounded host memory; the browser session holds an opaque
local token. Every rerun and execution boundary checks the uncached provider session:
verified email, matching user/session IDs, future expiry, no ban, exact configured
email. Administrator classification also requires the exact issuer and explicitly
pinned immutable account ID. No first-login pin, email-only admin fallback or trust
in provider roles. Recreated same-email accounts with another ID are rejected.

EmailIdentity is separate from the existing live Principal. Even the pinned admin
has fictional demo access only in this candidate and cannot request live grants or
approve them in the browser. Testers retain separate access. Financial approval
belongs to PR #10's trusted-PC operator after reviewed integration. Do not fabricate
a Google subject or copy a Neon ID into the old ledger setup. Later integration must
adopt the issuer-scoped identity contract and test the full combined release.

## Private setup after independent review
Keep all live/quota/persistent-ledger confirmation flags at zero.

| Variable | Meaning |
| --- | --- |
| AGENTS365_NEON_AUTH_URL | Exact Neon branch URL; unset disables email login |
| AGENTS365_NEON_AUTH_ORIGIN | Trusted HTTPS app origin, no trailing slash |
| AGENTS365_SUPER_ADMIN_EMAIL | Owner-designated email |
| AGENTS365_NEON_ADMIN_USER_ID | Operator-verified immutable account ID |
| AGENTS365_NEON_ENROLLMENT_ENABLED | 0 normally; 1 during supervised enrollment |

1. Review the exact PR and integration before deployment. Choose the intended auth
   branch; do not silently promote review-branch settings into production.
2. Require email/password, OTP verification, revoke-on-password-reset, automatic
   post-verification sign-in off, and only the app origin trusted.
3. During supervised enrollment, open provider signup and set app enrollment to 1.
   The account holder enters a new password and the emailed code privately. The agent
   does not send messages, generate/read passwords or manually mark email verified.
   App enrollment accepts only the designated email.
4. Before pinning, login is a verified account awaiting operator confirmation.
   The owner verifies email, verified state and immutable ID in Neon Console with
   the account holder, then configures the ID privately. Never trust an ID from an
   untrusted browser form. Nothing promotes the first signup automatically.
5. Close provider signup (disable_sign_up=true) and app enrollment (0). Sign in again;
   verify admin classification, no browser financial/live controls, logout and
   revocation. Never put the SQL owner/approver DSN in Render.

## Bounds and operating limits
- Login/enroll/verify: 30 global, 10 per browser/account per 300 seconds; concurrency
  two global and one per browser/account. Email-triggering app calls: 6 global/account,
  3 per browser per hour. Direct provider requests bypass app quotas; provider-side
  controls and closed signup remain necessary.
- Revalidation/logout: 120 global/account, 30 per browser per minute; concurrency
  two global and one per browser/account. At most 128 local sessions, absolute
  15-minute expiry, browser-bound. Config change/expiry/logout/restart revokes locally.
- Direct HTTPS verifies CA/hostname; fixed configured Neon endpoint, no redirects,
  proxies or retries. Requests <=4 KiB, responses <=64 KiB, three-second socket timeout
  and eight-second response deadline. Duplicate JSON keys/nonfinite values rejected.
- Outage/revocation/mismatch/rate exhaustion ends local access. Logout invalidates
  locally before best-effort remote signout; failure does not prove remote revocation.
  Fixture caches contain no cookies, identities or authorization decisions.
- Reruns retain access; full reload/restart/new browser requires sign-in again.
  Single process/instance only. F-17/F-18, shared-budget starvation, network flooding,
  MFA and durable browser-session restoration remain unresolved.
- Password recovery is provider/operator managed. No reset or account-management
  endpoints are exposed. Production custom email delivery is still required by
  Neon's checklist; no paid mailer or production email service is authorized.

## Actual setup and verification limits — 1 December 2026
An isolated agents365-auth-review branch exists on the existing Free project,
fixed 0.25 CU, plan-default suspension. Auth requires OTP verification, automatic
verification sign-in is off, revoke-on-reset is on, signup is closed.
No account created, email sent, SQL password read/reset, main ledger migration,
Render modification, merge or deployment.

The local OpenAPI request failed DNS resolution and the web tool could not access
that endpoint. Implementation uses the primary documented contracts below. Mocked
tests/CI do not prove the hosted provider version's complete behavior. Actual signup,
email delivery, verification, login/logout, revocation and runtime TLS validation
remain required private operator acceptance checks before activation.

Rollback: leave draft unmerged; after reviewed rollout disable email configuration
while retaining tester restrictions and all accounting/auth data. Removing both
login configurations reopens the original guest demo. Preserve the review branch;
no automatic deletion or ledger reset.

## Primary references (checked 1 December 2026)
- https://neon.com/docs/auth/authentication-flow
- https://neon.com/docs/auth/guides/plugins/openapi
- https://neon.com/docs/auth/guides/email-verification
- https://neon.com/docs/auth/production-checklist
- https://better-auth.com/docs/authentication/email-password
- https://better-auth.com/docs/concepts/session-management
- https://better-auth.com/docs/plugins/email-otp
