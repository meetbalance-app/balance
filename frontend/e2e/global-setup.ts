import fs from "node:fs";

import { type APIRequestContext, request } from "@playwright/test";

import { generateTotp } from "./helpers/totp";
import { AUTH_DIR, CREDS_FILE, E2E_PASSWORD, E2E_USERNAME, STATE_FILE } from "./helpers/session";

const TOTP_STEP_MS = 30_000;

/**
 * Log in through the two-step flow, tolerating TOTP replay protection: the backend rejects a
 * code whose 30s window was already consumed (e.g. by a login in the same window), so on a 401
 * we wait for the next window and retry with a fresh code.
 */
async function loginWithFreshTotp(ctx: APIRequestContext, secret: string): Promise<void> {
  for (let attempt = 0; attempt < 3; attempt++) {
    const login = await ctx.post("/api/v1/auth/login", {
      data: { username: E2E_USERNAME, password: E2E_PASSWORD },
    });
    if (!login.ok()) throw new Error(`login failed: ${login.status()} ${await login.text()}`);
    const challenge = (await login.json()).challenge;
    const totp = await ctx.post("/api/v1/auth/login/totp", {
      data: { challenge, code: generateTotp(secret) },
    });
    if (totp.ok()) return;
    if (attempt === 2) {
      throw new Error(`login/totp failed: ${totp.status()} ${await totp.text()}`);
    }
    // Same-window replay — wait until the next TOTP window, then retry with a new code.
    await new Promise((r) => setTimeout(r, TOTP_STEP_MS - (Date.now() % TOTP_STEP_MS) + 500));
  }
}

/**
 * Provisions the single account (with mandatory TOTP 2FA) the specs log in as, and saves an
 * authenticated storageState for the session-requiring specs.
 *
 * On a fresh DB (the CI path) the session cookie is taken straight from `setup/confirm`, which
 * already logs the user in — so no second TOTP is spent and there is no replay window to race.
 * On a re-run against a persisted DB it reuses the saved creds and does a replay-safe login.
 */
export default async function globalSetup(): Promise<void> {
  const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3000";
  fs.mkdirSync(AUTH_DIR, { recursive: true });
  const ctx = await request.newContext({ baseURL });

  const status = await (await ctx.get("/api/v1/auth/status")).json();

  if (!status.setup_complete) {
    const setup = await ctx.post("/api/v1/auth/setup", {
      data: { username: E2E_USERNAME, password: E2E_PASSWORD },
    });
    if (!setup.ok()) throw new Error(`setup failed: ${setup.status()} ${await setup.text()}`);
    const secret = (await setup.json()).secret;
    const confirm = await ctx.post("/api/v1/auth/setup/confirm", {
      data: { username: E2E_USERNAME, password: E2E_PASSWORD, code: generateTotp(secret) },
    });
    if (!confirm.ok()) {
      throw new Error(`setup/confirm failed: ${confirm.status()} ${await confirm.text()}`);
    }
    fs.writeFileSync(
      CREDS_FILE,
      JSON.stringify({ username: E2E_USERNAME, password: E2E_PASSWORD, secret }, null, 2),
    );
    // `setup/confirm` set the session cookie on this context — capture it directly.
  } else {
    if (!fs.existsSync(CREDS_FILE)) {
      throw new Error(
        "Backend already set up but e2e/.auth/creds.json is missing — reset the E2E DB.",
      );
    }
    const secret = JSON.parse(fs.readFileSync(CREDS_FILE, "utf8")).secret;
    await loginWithFreshTotp(ctx, secret);
  }

  await ctx.storageState({ path: STATE_FILE });
  await ctx.dispose();
}
