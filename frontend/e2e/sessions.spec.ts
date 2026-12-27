import { test, expect } from "@playwright/test";

/**
 * DEVICES AND SESSIONS, END TO END (#1381, #1087): the list the running app draws from the real
 * backend. The component test hands the list its rows; this one reads the rows the stack itself
 * keeps for the session global setup signed in.
 *
 * ONE DEVICE, AND WHY. Signing a second device in for the purpose needs the password and a TOTP
 * code, and both are shared: a code works once per 30-second step, and the login brake allows ten
 * attempts a minute per address. Measured in the full gate on 25 September 2026, a spec that did
 * so while three other workers spent codes made the passkey spec flaky and pushed the proxy-trust
 * spec into the brake's 429. Signing a device out is covered where it can be done without that
 * cost: the backend's session tests and the list's component test. What only a browser can show is
 * here: this device's row, marked, with no sign-out of its own.
 */
test("the sessions topic lists this device, marked, without a sign-out of its own", async ({
  page,
}) => {
  await page.goto("/settings/sessions");
  const own = page.locator('[data-session-row="this-device"]');
  await expect(own).toBeVisible({ timeout: 15_000 });
  await expect(own.getByText("this device", { exact: true })).toBeVisible();
  // The account menu signs this device out; its row does not offer it a second time.
  await expect(own.getByRole("button", { name: "Sign out" })).toHaveCount(0);
});
