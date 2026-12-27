import { test, expect } from "@playwright/test";
import { AVATAR_NAME } from "./helpers/session";

// The consent journey up to (but not through) the bank redirect, with both calls stubbed in the
// browser. The whole roundtrip, against the stack's mock bank, is enable-banking-roundtrip.spec.ts
// (#1949); neither lets a real Enable Banking request leave CI.

/**
 * OPEN THE ACCOUNTS PANEL. Accounts and bank connections used to be two settings sections; they
 * are one panel now, reached from the user menu on the dashboard. These specs asked /settings for
 * them and found nothing — which is a correct failure, and this is the correct repair.
 */
async function openAccountsPanel(page: import("@playwright/test").Page) {
  await page.goto("/");
  // The trigger's accessible name is the USERNAME when there is one, and "Account" only when
  // there is not — so a `/^account$/` selector finds it on a fresh install and nowhere else. The
  // menu it opens is the stable thing: `role="menu"` with a fixed label.
  await page.getByRole("button", { name: AVATAR_NAME }).first().click();
  await page
    .getByRole("menu", { name: /^account$/i })
    .getByRole("menuitem", { name: /^accounts$/i })
    .click();
}

test.describe("Enable Banking consent", () => {
  test("the bank-link consent dialog opens without calling an external bank", async ({ page }) => {
    /* 15s for the button, then a retry loop budgeted at 20s with 3s and 1.5s waits inside it:
       39.5s of stated patience in a 30s test, so the loop was cut off before it could use what it
       was given. See frontend/scripts/check-e2e-timeout-budget.mjs. */
    test.setTimeout(60_000);

    // Stub the two outbound Enable Banking calls so nothing leaves CI and the picker is
    // deterministic. list-aspsps normally reaches EB with the configured certificate.
    await page.route("**/api/v1/sync/list-aspsps**", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ country: "NL", aspsps: ["ABN AMRO", "ING Bank", "Rabobank"] }),
      }),
    );
    await page.route("**/api/v1/sync/connect**", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ auth_url: "about:blank", message: "stubbed" }),
      }),
    );

    await openAccountsPanel(page);
    const connect = page.getByRole("button", { name: /link account/i }).first();
    await expect(connect).toBeVisible({ timeout: 15_000 });

    // Open the bank picker. Retry the click until it renders (the button's onClick needs React
    // to have hydrated); only click while it isn't open yet, so we never re-click a button the
    // modal now covers. A stubbed bank appearing proves the consent picker is functional.
    const bank = page.getByText("ABN AMRO");
    await expect(async () => {
      if (!(await bank.count())) await connect.click({ timeout: 3000 });
      await expect(bank.first()).toBeVisible({ timeout: 1500 });
    }).toPass({ timeout: 20_000 });
  });
});

test.describe("Enable Banking consent is gated", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("listing banks for consent requires authentication", async ({ request }) => {
    const res = await request.get("/api/v1/sync/list-aspsps?country=NL");
    expect([401, 403]).toContain(res.status());
  });
});
