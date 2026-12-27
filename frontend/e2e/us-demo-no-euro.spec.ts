import { test, expect, type Page } from "@playwright/test";

/**
 * THE AMERICAN DEMO SHOWS NO EURO (#1851). An installation with country US computes and shows
 * dollars: the American demo household (`backend/app/services/demo_household_us.py`) is one, its
 * base currency USD, and no screen it reaches may print a euro — not the dashboard, the budgets,
 * Insights, the report builder nor Settings → Country and time zone, which names the base.
 *
 * IT RUNS AGAINST A DEMO FRONTEND, which the isolated stack (`scripts/e2e_local.sh`) does not
 * start: `PLAYWRIGHT_DEMO_URL` names one (the demo frontend of a box with `DEMO_INSTANCE=true`,
 * port 3001), and without it the spec is skipped. The household is picked on the address
 * (`?household=us`, `frontend/lib/demo-household.mjs`) and the visitor signed in the way the demo
 * signs one in (`/auth/demo-login`, demo / balance, no second factor).
 *
 * The backend half, every answer those screens read searched for an EUR or a €, is
 * `backend/tests/test_the_american_demo_shows_no_euro.py`; it runs without a browser.
 */
const DEMO_URL = process.env.PLAYWRIGHT_DEMO_URL;

/** What a figure in euros looks like on any of these screens, in any notation. */
const EURO = /€|\bEUR\b/;

const SCREENS = ["/", "/budgets", "/insights", "/insights/builder", "/settings/region"];

async function signIn(page: Page): Promise<void> {
  await page.goto("/?household=us");
  const login = await page.request.post("/api/v1/auth/demo-login", {
    data: { username: "demo", password: "balance" },
  });
  expect(login.ok(), `demo login: ${login.status()} ${await login.text()}`).toBeTruthy();
  const region = await page.request.get("/api/v1/region");
  expect(await region.json()).toMatchObject({ country: "US", base_currency: "USD" });
}

test.describe("the American demo household", () => {
  test.skip(!DEMO_URL, "PLAYWRIGHT_DEMO_URL names no demo frontend to walk");
  test.use({ baseURL: DEMO_URL, storageState: { cookies: [], origins: [] } });

  test("shows dollars and no euro on any screen it reaches", async ({ page }) => {
    await signIn(page);
    for (const screen of SCREENS) {
      await page.goto(screen);
      // NOT `networkidle`: the chrome keeps polling. A dollar figure on the page is the sign that
      // the figures arrived, and the page is read once they have.
      await expect(page.locator("main")).toContainText("$", { timeout: 20_000 });
      const text = await page.locator("body").innerText();
      expect(text.match(EURO), `${screen} prints a euro`).toBeNull();
    }
  });
});
