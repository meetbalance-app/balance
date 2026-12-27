# Security Policy

Balance handles sensitive personal financial data, so security reports are taken
seriously and welcomed.

## Reporting a vulnerability

**Please do not open a public issue for security problems.** Report them privately:

- **Email** (preferred): **support@meetbalance.app**
- **GitHub private vulnerability reporting**, once this repository is public: open a
  draft advisory at <https://github.com/meetbalance-app/balance/security/advisories/new>.
  Only you and the maintainer see it, and a fix and a CVE are coordinated there. Until
  the repository is public, that address answers 404.

The landing site publishes the mail route at `/.well-known/security.txt` (RFC 9116),
and adds the GitHub route once the repository is public.

Include what you found, how to reproduce it, and the impact. You'll get an
acknowledgement as quickly as possible, and a fix coordinated before any public
disclosure.

## Supported versions

Balance is a **rolling-release**, self-hosted application: each instance updates in place via
`scripts/apply_update.sh` (`git pull --ff-only` on the checked-out branch) or a fresh
`install.sh` (which resets to `origin/main`). The displayed version is derived from git.

| Version | Supported |
|---|---|
| `main` (latest commit) | ✅ — the only supported line |
| Any older commit | ❌ — not backported; update in place to pick the fix up |

There are no long-term-support branches and no maintained release branches. Security fixes land
on `main`, and every instance picks them up the next time it updates.

**Tags are artifacts, not a support line.** A tagged release publishes release notes and
CycloneDX SBOMs (with a Sigstore build-provenance attestation) for that commit — supply-chain
transparency, not a separately-maintained version. **Pinning an install to a tag is not
supported today:** the in-place updater pulls the checked-out *branch*, and a tag checkout
leaves the repo on a detached HEAD where that update fails outright.

**What support means here.** Balance is maintained by one person, part-time. You can expect a
human reply and a fix on `main` within the [response targets](#response-targets) below — not a
commercial SLA, a backport to an older commit, or a patched build for a pinned version. For a
self-hoster the fastest path to safety is simply an up-to-date instance.

## Response targets

These are the maintainer's good-faith targets for a **solo, part-time** project — not a
contractual SLA:

| Stage | Target |
|---|---|
| Acknowledge your report | within **3 business days** |
| Initial severity assessment | within **7 days** |
| Fix on `main` — critical / high | target within **30 days** of confirmation |
| Fix on `main` — medium / low | no fixed date — batched with routine work on `main` |
| Coordinated public disclosure | once a fix ships, or **90 days**, whichever comes first |

If a report qualifies for a CVE, an identifier will be requested via GitHub's security-advisory
process and you'll be credited unless you prefer to remain anonymous.

## Scope

Balance is **single-user and self-hosted** — there is no shared multi-tenant
service to attack. The most relevant areas are:

- the authentication / session / 2FA flow,
- the Enable Banking (PSD2) integration and stored tokens/keys,
- encryption of secrets at rest,
- anything that could leak financial data or let an unauthenticated request
  reach `/api/v1/*`.

## What we already do

- Every `/api/v1/*` route requires a session cookie, the machine `API_TOKEN` or a
  named API key within its scopes, except the open routes listed in
  `backend/app/api/deps.py` (`_OPEN_AUTH_PREFIXES`) and `OPTIONS` requests. The open
  routes are the bootstrap and the public ones: `/api/v1/auth/status`,
  `/api/v1/auth/setup*`, `/api/v1/auth/login*`, `/api/v1/auth/webauthn/login*`
  (passkey sign-in), `/api/v1/auth/demo-login` (refused unless demo mode is on),
  `/api/v1/auth/logout` (signing out; a live session is ended only with its CSRF token),
  `/api/v1/auth/password-reset*` (a one-time reset link minted on the host; its token, sent
  in the body, is the credential), `/api/v1/sync/callback` (the bank's redirect), `/api/v1/waitlist` and
  `/api/v1/founding*`. Unsafe methods in a signed-in session require a CSRF token.
  Once `API_TOKEN` is set, which a production install must do, `/api/v1/system/*` and
  `/api/v1/apikeys` also require the session or the machine token, so a named API key
  is refused there whatever its scopes.
- Passwords use Argon2id; session tokens are stored only as SHA-256 hashes;
  TOTP secrets and notification targets are Fernet-encrypted with a key derived
  (HKDF-SHA256) from `SECRET_KEY`.
- The Enable Banking private key/cert must be `chmod 0600` (validated at startup),
  and the key must be RSA of at least 2048 bits: a shorter key is refused at upload
  and not used for signing.
- Strict security headers + CSP, HSTS in production, per-IP rate limiting on
  sync/login, LIKE-wildcard escaping, and export row caps.
- A repository secret-pattern scan and a dependency vulnerability audit
  (`scripts/audit_dependencies.sh`) run in the pre-push gate
  (`scripts/release_preflight.sh`) and in CI on every change.

## Keeping your instance safe

- Run `bash scripts/audit_dependencies.sh` regularly (it's part of
  `release_preflight.sh`) and apply dependency fixes promptly.
- Keep `SECRET_KEY` and the Enable Banking cert backed up **and** secret — see
  [docs/self-hosting/backup-and-recovery.md](docs/self-hosting/backup-and-recovery.md).
- Use a strong password + 2FA, and serve only over HTTPS in production.
