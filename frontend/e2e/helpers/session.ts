import fs from "node:fs";
import path from "node:path";

import type { BrowserContext } from "@playwright/test";

// Deterministic credentials for the single E2E account. The password satisfies the
// backend's complexity rules; the TOTP secret is captured at setup time.
export const E2E_USERNAME = "e2e-user";
export const E2E_PASSWORD = "e2e-Password-123!";

/**
 * THE AVATAR'S NAME: the username, or "Account" without one — and after a failed task, the count
 * behind it (`header.tsx`: "e2e-user, 3 tasks failed"). `import-suspect.spec.ts` fails an import on
 * purpose, the activity list keeps a failure for 24 hours, and every spec that asked for the exact
 * name after it found no avatar: `new-surfaces` on 6 October 2026 (#2138). Anchored at both ends,
 * so "Accounts" and the "Account: …" filter chip are not it.
 */
export const AVATAR_NAME = new RegExp(`^(${E2E_USERNAME}|account)(, .+)?$`, "i");

export const AUTH_DIR = path.join(__dirname, "..", ".auth");
export const CREDS_FILE = path.join(AUTH_DIR, "creds.json");
export const STATE_FILE = path.join(AUTH_DIR, "state.json");

export type Creds = { username: string; password: string; secret: string };

export function readCreds(): Creds {
  return JSON.parse(fs.readFileSync(CREDS_FILE, "utf8")) as Creds;
}

/**
 * THE SUITE'S SESSION, HANDED ON (#1767). A passed re-confirmation revokes the session it ran in and
 * the cookie names the new one; the next test starts from state.json, so the cookie goes back there.
 * Only the cookies, as global setup writes them: the page's local storage holds what a test switched
 * on (the app lock), which the next test must not inherit.
 */
export async function handOnTheSession(context: BrowserContext): Promise<void> {
  const { cookies } = await context.storageState();
  fs.writeFileSync(STATE_FILE, JSON.stringify({ cookies, origins: [] }, null, 2));
}
