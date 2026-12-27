import { test, expect, type Page } from "@playwright/test";

import { handOnTheSession, readCreds } from "./helpers/session";
import { generateTotp } from "./helpers/totp";
import en from "../src/lib/i18n/messages/en.json";
import nl from "../src/lib/i18n/messages/nl.json";

/**
 * A PASSKEY, END TO END, WITH REAL CRYPTOGRAPHY — the coverage this repository did not have.
 *
 * Measured before this file was written: `startAuthentication`, `startRegistration` and
 * `browserSupportsWebAuthn` appeared in exactly TWO files across `src/` and `e2e/`, and both were
 * the source that calls them. Nothing drove a ceremony. So when `@simplewebauthn/browser` went from
 * 13 to 14, a green type-check, 1583 unit tests and the whole Playwright suite said nothing about
 * whether a passkey still worked — the one question that bump raises.
 *
 * WHY A VIRTUAL AUTHENTICATOR IS NOT A MOCK, which is the point of doing it this way. Chromium's
 * `WebAuthn.addVirtualAuthenticator` (CDP) is a real CTAP2 authenticator inside the browser: it
 * generates a real key pair and signs the real challenge. Nothing is stubbed — the browser runs
 * `navigator.credentials`, `@simplewebauthn/browser` marshals the result, and the backend verifies
 * the signature with `py_webauthn` before storing a credential. A break anywhere in that chain
 * fails these tests, which is exactly what a version bump needs.
 *
 * THE STACK HAD TO BE FIXED BEFORE THE TEST COULD EXIST, and that is recorded in
 * `scripts/e2e_local.sh`: it read the production `WEBAUTHN_RP_ID` and `WEBAUTHN_ORIGIN` out of
 * backend/.env, so the server told the browser the relying party was the live domain. That is why
 * this file is new rather than old — a second instance of #503.
 */

/** A string in either language: a reload repaints in the account's own locale, which another spec
 *  may have left Dutch on the server. */
function either(...pairs: [string, string][]): RegExp {
  const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(pairs.flat().map(escape).join("|"), "i");
}
const LOCKED = either([en.authAppLock.title, nl.authAppLock.title]);

/** A platform authenticator that is already present and verified — no prompt to dismiss. */
async function addAuthenticator(page: Page): Promise<void> {
  const client = await page.context().newCDPSession(page);
  await client.send("WebAuthn.enable");
  await client.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
}

/**
 * Enrol a passkey through App lock, which is where the product offers one.
 *
 * THE LOCK SCREEN IS THE RECEIPT. Enabling the lock locks the app immediately, so the settings
 * card never gets to say "enabled" — the whole screen is replaced by the gate. Waiting for that
 * gate is therefore the assertion that registration succeeded: it is reached only after
 * `/webauthn/register/verify` returned verified.
 */
async function enrolPasskey(page: Page): Promise<void> {
  // ADR-0022: `/settings` redirects to the first topic; the lock lives on its own.
  await page.goto("/settings/app-lock");
  const enable = page.getByRole("button", { name: /Enable passkey lock/i });
  await expect(enable).toBeVisible({ timeout: 30_000 });
  await enable.click();

  /* THE PASSWORD AND THE CODE FIRST (#1353): a passkey signs in on its own, so the server asks for
     both before it hands out a registration. A code works once per 30-second step and the other
     specs spend steps too, so a refusal waits for the next step instead of trying again at once —
     every try counts towards the login brake's ten a minute. */
  const { password, secret } = readCreds();
  const panel = page.getByRole("dialog");
  const locked = page.getByRole("heading", { name: /App locked/i });
  await panel.getByLabel(/Current password/i).fill(password);
  for (let attempt = 1; ; attempt++) {
    await panel.getByLabel(/Verification code/i).fill(generateTotp(secret));
    await panel.getByRole("button", { name: /Enable passkey lock/i }).click();
    await expect(locked.or(panel.getByRole("alert"))).toBeVisible({ timeout: 30_000 });
    if (await locked.isVisible()) return;
    expect(attempt, "the step-up was refused on three successive steps").toBeLessThan(3);
    await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 500);
  }
}

test.describe("a passkey, with a real authenticator", () => {
  /* Both tests wait on two ceremonies at 30s each — 60s of stated patience inside the 30s test
     timeout `playwright.config.ts` sets, so the second wait could never have its stated length.
     A ceremony is a real round trip through the virtual authenticator and the server, and the
     first one in a run pays for a cold backend; the numbers are the ones the file already chose,
     this only makes them reachable.

     150s, not the 90s this first said. `enrolPasskey()` holds two more 30s waits, and a helper's
     cost belongs to every test that calls it — the gate could not see that when 90s was written,
     and said so itself once it could. */
  test.describe.configure({ timeout: 150_000 });

  /* THE SUITE'S SESSION, HANDED ON (#1767). Re-confirming revokes the session it ran in, and the
     cookie now names the new one; the next test of this project starts from state.json, so the new
     cookie goes back there (`handOnTheSession`). The project runs after the others, one test at a time
     (`playwright.config.ts`), so nothing else reads the file meanwhile. */
  test.afterEach(async ({ context }) => {
    await handOnTheSession(context);
  });

  test("registers, then unlocks — both ceremonies verified by the server", async ({ page }) => {
    await addAuthenticator(page);
    await enrolPasskey(page);

    /* NOTHING UNDER THE LOCK (#2755). A reload while locked is the cold start the help promises
       covers the app "before Balance draws anything": the page below is not in the DOM at all, not
       even hidden, and none of its reads goes out. The settings page's passkey list stands for
       every read the page would make. */
    const passkeyListReads: string[] = [];
    /* NOR THE PALETTE OR THE SHORTCUTS (#2765). The palette read the accounts as it mounted and
       opened on Ctrl+K under the lock. */
    const accountReads: string[] = [];
    page.on("request", (request) => {
      if (request.method() === "GET" && request.url().includes("/auth/webauthn/credentials")) {
        passkeyListReads.push(request.url());
      }
      if (request.url().includes("/api/v1/accounts")) {
        accountReads.push(request.url());
      }
    });
    await page.reload();
    await expect(page.getByRole("heading", { name: LOCKED })).toBeVisible({ timeout: 30_000 });
    await expect(page.locator("main")).toHaveCount(0);
    expect(passkeyListReads).toEqual([]);
    await page.keyboard.press("Control+k");
    await page.keyboard.press("?");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    // Still locked: the unlock ceremony's round trips come after any read the keys above set off.
    expect(accountReads).toEqual([]);

    // AUTHENTICATION: `startAuthentication` -> POST /webauthn/authenticate/verify, where the server
    // verifies a signature over a challenge it issued itself. This is the assertion a mock cannot
    // produce, and getting back into the app is what proves it was accepted.
    await page
      .getByRole("button", { name: either([en.authAppLock.unlock, nl.authAppLock.unlock]) })
      .click();
    await expect(page.getByRole("heading", { name: LOCKED })).toHaveCount(0, {
      timeout: 30_000,
    });
    const lockSwitch = either(
      [en.settingsAppLock.enable, nl.settingsAppLock.enable],
      [en.settingsAppLock.disable, nl.settingsAppLock.disable],
    );
    await expect(page.getByRole("button", { name: lockSwitch })).toBeVisible({ timeout: 30_000 });
    // The unlock gives the page back: it is in the DOM again.
    await expect(page.locator("main")).toHaveCount(1);
    // And the palette with it.
    const palette = page.getByRole("dialog", {
      name: either([en.commandPalette.ariaLabel, nl.commandPalette.ariaLabel]),
    });
    await page.keyboard.press("Control+k");
    await expect(palette).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(palette).toHaveCount(0);
  });

  test("opens the front door, and no password or code is asked for", async ({ page, context }) => {
    await addAuthenticator(page);
    await enrolPasskey(page);

    /* Arrive as a stranger. The cookies go so there is no session; the local storage goes with
       them so the app-lock gate does not stand in front of the login form. The AUTHENTICATOR
       stays, because it belongs to the browser rather than to the site — which is the whole
       premise of a passkey. */
    await context.clearCookies();
    await page.goto("/");
    await page.evaluate(() => localStorage.clear());
    await page.reload();

    await expect(page.locator('input[type="password"]')).toBeVisible({ timeout: 30_000 });
    await page.getByRole("button", { name: /Sign in with passkey/i }).click();

    /* THE WHOLE CLAIM OF THE FEATURE: a passkey carrying user verification is a complete login, so
       the password field goes and the TOTP step never appears. Asserted as an absence AND a
       presence, because either alone would also pass on a screen that simply broke. */
    await expect(page.locator('input[type="password"]')).toHaveCount(0, { timeout: 30_000 });
    await expect(page.locator('input[inputmode="numeric"]')).toHaveCount(0);
    await expect(page.getByRole("link", { name: /To dashboard/i })).toBeVisible();
  });
});
