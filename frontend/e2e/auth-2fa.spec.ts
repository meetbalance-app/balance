import { test, expect } from "@playwright/test";

import { generateTotp } from "./helpers/totp";
import { readCreds } from "./helpers/session";

// This describe runs unauthenticated — drop the config's default (authenticated) storageState.
test.use({ storageState: { cookies: [], origins: [] } });

test.describe("Authentication & 2FA", () => {
  test("unauthenticated access is gated to the login screen", async ({ page }) => {
    await page.goto("/settings");
    // Not logged in → the password login form must be shown (no app content leaks through). The
    // form shows before the auth status answers (#2822), so it proves nothing until the answer is
    // in: the gate's verdict is the screen after it (#2824).
    await expect(page.locator('[data-auth-shell][data-auth-status="answered"]')).toBeVisible();
    await expect(page.locator('input[type="password"]')).toBeVisible();
  });

  test("a wrong password is rejected and never reaches the 2FA step", async ({ page }) => {
    const { username } = readCreds();
    await page.goto("/");
    const totp = page.locator('input[inputmode="numeric"]');
    // Submit wrong credentials; retry the click until hydration attaches the handler. The
    // password step must persist (the TOTP step must never appear for a bad password).
    await expect(async () => {
      await page.fill('input[autocomplete="username"]', username);
      await page.fill('input[type="password"]', "definitely-the-wrong-password");
      await page.click('button[type="submit"]', { timeout: 3000 });
      // Give the request a beat, then assert we did NOT advance to the TOTP step.
      await page.waitForTimeout(500);
      await expect(totp).toHaveCount(0);
    }).toPass({ timeout: 15_000 });
    await expect(page.locator('input[type="password"]')).toBeVisible();
  });

  test("password + TOTP completes the real two-step 2FA login", async ({ page }) => {
    /* THE RETRY BUDGET HAS TO FIT INSIDE THE TEST, and it did not. The two `toPass` wrappers below
       are allowed 15s and 40s, and the clicks inside them another 3s each — 65s of stated patience
       inside `playwright.config.ts`'s 30s test timeout. So every retry past the half-minute mark
       was a promise the runner could not keep: the test passed whenever it did not need its
       budget and died at 30s whenever it did, which reads as flake and is arithmetic. Measured on
       7 September 2026: four green preflight runs, then one where the submit button was still
       `disabled` from the previous attempt and the whole test was cut off mid-retry.

       120s: step 1's 18s, then step 2's three tries of up to 8.5s each and the two waits of up to
       30.5s between them for the next 30-second window (#1379, below). */
    test.setTimeout(120_000);

    const { username, password, secret } = readCreds();
    await page.goto("/");
    const totp = page.locator('input[inputmode="numeric"]');

    // Step 1 — password. Retry until the TOTP step appears (absorbs dev-mode hydration latency
    // and any accidental native form submit before React attaches the handler).
    await expect(async () => {
      if (!(await totp.isVisible().catch(() => false))) {
        await page.fill('input[autocomplete="username"]', username);
        await page.fill('input[type="password"]', password);
        await page.click('button[type="submit"]', { timeout: 3000 });
      }
      await expect(totp).toBeVisible({ timeout: 1500 });
    }).toPass({ timeout: 15_000 });

    // Step 2 — TOTP. A code works once per 30-second step, and the setup in `global-setup.ts` spends
    // the step it confirmed with (#1379), as the other specs spend steps. So a refusal waits for the
    // next step instead of trying again at once: every try counts towards the login brake's ten a
    // minute, and trying again at once inside one spent step answered "Too many attempts" (measured
    // 29 September 2026, nine tries in the 40s this loop used to allow).
    for (let attempt = 1; ; attempt++) {
      const signedIn = await (async () => {
        await totp.fill(generateTotp(secret));
        await page.click('button[type="submit"]', { timeout: 3000 });
        await expect(totp).toHaveCount(0, { timeout: 5000 });
      })().then(
        () => true,
        () => false,
      );
      if (signedIn) break;
      expect(attempt, "the code was refused on three successive steps").toBeLessThan(3);
      await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 500);
    }

    // Landed in the app: the login form is gone.
    await expect(page.locator('input[type="password"]')).toHaveCount(0);

    // And the account button already carries the name. Seen on 13 September 2026: after an
    // in-page login the avatar read "?" until a full refresh, because the status it derived the
    // letter from was taken while logged out and held no name. The login response carries it, so
    // the button is labelled with the username and shows its first letter on the first paint —
    // no reload between the TOTP step and this assertion.
    const avatar = page.getByRole("button", { name: username, exact: true });
    await expect(avatar).toBeVisible();
    await expect(avatar).toHaveText(username.charAt(0).toUpperCase());
  });
});
