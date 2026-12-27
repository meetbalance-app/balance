import { defineConfig } from "@playwright/test";

/**
 * HTTPS WITH THE INSTALLATION'S OWN AUTHORITY (#1764) — a run of its own, never part of `e2e/`.
 *
 * The spec in `e2e-tls/` needs what the everyday suite does not have: the dashboard on HTTPS by a
 * NAME, and the authority that signed its certificate trusted by the browser that opens it. A
 * passkey is only worth testing there: Chromium's virtual authenticator does not check the page's
 * certificate itself, so a passkey "ok" behind a certificate error would mean nothing. The spec
 * therefore opens the page without `ignoreHTTPSErrors`, and fails before any ceremony when the
 * authority is not trusted.
 *
 * What the run needs (`.github/workflows/install-test.yml` sets it up on a fresh install):
 *   BALANCE_TLS_URL         https://<name>:<port> — the dashboard, as a device opens it
 *   BALANCE_TLS_SETUP_URL   a plain-HTTP loopback address of the same dashboard, for the account
 *                           (default http://127.0.0.1:<port of BALANCE_TLS_URL>)
 *   BALANCE_TLS_HOST_RULES  optional Chromium --host-resolver-rules, when <name> is not in DNS
 *   BALANCE_TLS_ISSUER      optional: a string the certificate's issuer must contain
 *   the authority trusted in the NSS database of the user running the browser
 *   ($HOME/.pki/nssdb — `certutil -A -t "C,,"`), and in NODE_EXTRA_CA_CERTS for Node's requests.
 *
 *   npx playwright test -c playwright.tls.config.ts
 */
export default defineConfig({
  testDir: "./e2e-tls",
  // Two passkey ceremonies and up to three authenticator-code windows of 30 s each.
  timeout: 240_000,
  retries: 0,
  workers: 1,
  reporter: [["list"]],
});
