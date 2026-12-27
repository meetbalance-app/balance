import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import {
  type BrowserContext,
  type CDPSession,
  type Page,
  chromium,
  expect,
  request,
  test,
} from "@playwright/test";

import {
  AUTH_DIR,
  CREDS_FILE,
  type Creds,
  E2E_PASSWORD,
  E2E_USERNAME,
} from "../e2e/helpers/session";
import { generateTotp } from "../e2e/helpers/totp";

/**
 * THE DASHBOARD ON HTTPS, AS A DEVICE THAT TRUSTS THE INSTALLATION'S AUTHORITY SEES IT (#1764).
 *
 * One browser profile on disk — not an off-the-record context, where Chromium would report the
 * app as not installable for that reason alone — opens the dashboard by its name and checks, in
 * order: the certificate is accepted (no `ignoreHTTPSErrors`: an untrusted authority fails the
 * first navigation, and with it every test after), the page is a secure context, the session
 * cookie carries `Secure`, a service worker is registered and Chromium reports nothing standing in
 * the way of installing the app, and a passkey registered after the step-up signs in on its own.
 * The same spec runs behind a reverse proxy with a certificate of its own: point BALANCE_TLS_URL at
 * the proxy. How to run it: `playwright.tls.config.ts`.
 */

const TLS_URL = process.env.BALANCE_TLS_URL ?? "";
const SETUP_URL =
  process.env.BALANCE_TLS_SETUP_URL ||
  (TLS_URL ? `http://127.0.0.1:${new URL(TLS_URL).port || "443"}` : "");
const HOST_RULES = process.env.BALANCE_TLS_HOST_RULES ?? "";
const ISSUER = process.env.BALANCE_TLS_ISSUER ?? "";
const TOTP_STEP_MS = 30_000;

test.describe.configure({ mode: "serial" });

let context: BrowserContext;
let page: Page;
let creds: Creds;

/** The single account, made over the loopback address, or the one an earlier run made. */
async function provision(): Promise<Creds> {
  const api = await request.newContext({ baseURL: SETUP_URL });
  const status = await (await api.get("/api/v1/auth/status")).json();
  if (status.setup_complete) {
    expect(fs.existsSync(CREDS_FILE), `set up already, and ${CREDS_FILE} is missing`).toBe(true);
    await api.dispose();
    return JSON.parse(fs.readFileSync(CREDS_FILE, "utf8")) as Creds;
  }
  const setup = await api.post("/api/v1/auth/setup", {
    data: { username: E2E_USERNAME, password: E2E_PASSWORD },
  });
  expect(setup.ok(), await setup.text()).toBe(true);
  const secret = (await setup.json()).secret as string;
  const confirm = await api.post("/api/v1/auth/setup/confirm", {
    data: { username: E2E_USERNAME, password: E2E_PASSWORD, code: await nextCode(secret) },
  });
  expect(confirm.ok(), await confirm.text()).toBe(true);
  const made = { username: E2E_USERNAME, password: E2E_PASSWORD, secret };
  fs.mkdirSync(AUTH_DIR, { recursive: true });
  fs.writeFileSync(CREDS_FILE, JSON.stringify(made, null, 2));
  await api.dispose();
  return made;
}

async function waitForNextCode(): Promise<void> {
  await new Promise((resolve) =>
    setTimeout(resolve, TOTP_STEP_MS - (Date.now() % TOTP_STEP_MS) + 500),
  );
}

/**
 * THE NEXT CODE THE SERVER TAKES, WAITING ONLY WHEN THERE IS NONE YET. The server accepts the
 * steps one before and one after its own (`verify_totp_step`, ±1) and only a step newer than the
 * last one consumed. A code for the oldest such step goes in at once; waiting for the next 30 s
 * boundary before every code, or sending a replay and waiting after its refusal, spent about 20 s
 * a sign-in. The step one behind is used only while 5 s of it remain, so the window cannot move
 * past it in flight. The last step handed out is kept beside the credentials, because the run
 * behind the proxy is a second process on the same account; a step handed out and refused only
 * makes the next one newer.
 */
let lastStep = Number.NEGATIVE_INFINITY;
const STEP_FILE = path.join(AUTH_DIR, "tls-totp-step");

async function nextCode(secret: string): Promise<string> {
  for (;;) {
    const now = Date.now();
    const current = Math.floor(now / TOTP_STEP_MS);
    const oldest = now % TOTP_STEP_MS < TOTP_STEP_MS - 5_000 ? current - 1 : current;
    const step = Math.max(lastStep + 1, oldest);
    if (step <= current + 1) {
      lastStep = step;
      fs.mkdirSync(AUTH_DIR, { recursive: true });
      fs.writeFileSync(STEP_FILE, String(step));
      return generateTotp(secret, step * TOTP_STEP_MS);
    }
    await waitForNextCode();
  }
}

test.beforeAll(async () => {
  test.setTimeout(120_000);
  expect(TLS_URL, "BALANCE_TLS_URL must be the dashboard's https:// address").toMatch(
    /^https:\/\//,
  );
  if (fs.existsSync(STEP_FILE)) lastStep = Number(fs.readFileSync(STEP_FILE, "utf8"));
  creds = await provision();
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "balance-tls-profile-"));
  context = await chromium.launchPersistentContext(profile, {
    channel: "chromium",
    baseURL: TLS_URL,
    ignoreHTTPSErrors: false,
    viewport: { width: 1280, height: 900 },
    args: HOST_RULES ? [`--host-resolver-rules=${HOST_RULES}`] : [],
  });
  page = context.pages()[0] ?? (await context.newPage());
});

test.afterAll(async () => {
  await context?.close();
});

test("the dashboard answers on a trusted certificate, in a secure context", async () => {
  const response = await page.goto("/");
  expect(response?.ok(), `GET / answered ${response?.status()}`).toBe(true);
  expect(new URL(page.url()).protocol).toBe("https:");
  const security = await response!.securityDetails();
  expect(security?.protocol ?? "").toMatch(/TLS/);
  expect(security?.subjectName ?? "").not.toBe("");
  if (ISSUER) expect(security?.issuer ?? "").toContain(ISSUER);
  expect(await page.evaluate(() => window.isSecureContext)).toBe(true);
});

test("the sign-in sets a Secure session cookie", async () => {
  const totp = page.locator('input[inputmode="numeric"]');
  await expect(async () => {
    if (!(await totp.isVisible().catch(() => false))) {
      await page.fill('input[autocomplete="username"]', creds.username);
      await page.fill('input[type="password"]', creds.password);
      await page.click('button[type="submit"]', { timeout: 3000 });
    }
    await expect(totp).toBeVisible({ timeout: 1500 });
  }).toPass({ timeout: 20_000 });
  for (let attempt = 1; ; attempt++) {
    await totp.fill(await nextCode(creds.secret));
    await page.click('button[type="submit"]');
    if (
      await totp.waitFor({ state: "detached", timeout: 5_000 }).then(
        () => true,
        () => false,
      )
    )
      break;
    expect(attempt, "the code was refused on three successive steps").toBeLessThan(3);
  }
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
  const session = (await context.cookies()).find((c) => c.name === "__Host-balance_session");
  expect(session, "no session cookie after the sign-in").toBeTruthy();
  expect(session!.secure, "the session cookie was set without Secure").toBe(true);
});

test("a service worker is registered and nothing stands in the way of installing the app", async () => {
  await page.goto("/");
  const state = await page.evaluate(async () => {
    const ready = navigator.serviceWorker.ready.then((reg) => reg.active?.state ?? "none");
    const late = new Promise<string>((resolve) =>
      setTimeout(() => resolve("not registered"), 30_000),
    );
    return Promise.race([ready, late]);
  });
  expect(state).toBe("activated");
  const cdp = await context.newCDPSession(page);
  // The manifest and the worker are fetched in the background; ask until Chromium has both.
  await expect(async () => {
    const { installabilityErrors } = await cdp.send("Page.getInstallabilityErrors");
    expect(installabilityErrors).toEqual([]);
  }).toPass({ timeout: 30_000 });
  await cdp.detach();
});

async function addAuthenticator(cdp: CDPSession): Promise<string> {
  await cdp.send("WebAuthn.enable");
  const { authenticatorId } = await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  return authenticatorId;
}

test("a passkey registered after the step-up signs in on its own", async () => {
  // Only with the authority trusted: the first test above opened this profile without
  // ignoreHTTPSErrors, and this page is still that secure origin.
  expect(new URL(page.url()).origin).toBe(new URL(TLS_URL).origin);
  expect(await page.evaluate(() => window.isSecureContext)).toBe(true);
  const cdp = await context.newCDPSession(page);
  const authenticatorId = await addAuthenticator(cdp);

  // Registration, behind the step-up: the password and a fresh authenticator code first.
  await page.goto("/settings/app-lock");
  await page.getByRole("button", { name: /Enable passkey lock/i }).click({ timeout: 30_000 });
  const panel = page.getByRole("dialog");
  const locked = page.getByRole("heading", { name: /App locked/i });
  await panel.getByLabel(/Current password/i).fill(creds.password);
  for (let attempt = 1; ; attempt++) {
    await panel.getByLabel(/Verification code/i).fill(await nextCode(creds.secret));
    await panel.getByRole("button", { name: /Enable passkey lock/i }).click();
    await expect(locked.or(panel.getByRole("alert"))).toBeVisible({ timeout: 30_000 });
    if (await locked.isVisible()) break;
    expect(attempt, "the step-up was refused on two successive steps").toBeLessThan(2);
  }
  const { credentials } = await cdp.send("WebAuthn.getCredentials", { authenticatorId });
  expect(credentials.map((c) => c.rpId)).toEqual([new URL(TLS_URL).hostname]);

  // Sign-in with it: no session, no password, no code.
  await context.clearCookies();
  await page.goto("/");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await expect(page.locator('input[type="password"]')).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: /Sign in with passkey/i }).click();
  await expect(page.locator('input[type="password"]')).toHaveCount(0, { timeout: 30_000 });
  await expect(page.locator('input[inputmode="numeric"]')).toHaveCount(0);
  await expect(page.getByRole("link", { name: /To dashboard/i })).toBeVisible();
  const session = (await context.cookies()).find((c) => c.name === "__Host-balance_session");
  expect(session?.secure).toBe(true);
  await cdp.detach();
});
