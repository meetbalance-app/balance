import { test, expect, type Page } from "@playwright/test";
import { AVATAR_NAME } from "./helpers/session";

/**
 * E2E coverage for the newer UI surfaces that had only component-level tests (#179):
 * the question screen's old door and manual-account typing. Both render without seeded data, so they are
 * exercised against the empty E2E account. Duplicate-merge with real duplicates has its own spec
 * (`duplicates.spec.ts`, which seeds its pair); multi-currency FX disclosure still needs a seeding
 * harness and is tracked separately.
 *
 * Specs run with the authenticated storageState from global-setup, and a redirect to the sign-in
 * screen fails them. They used to return early on it, green, having tested nothing (#1745). The auth
 * gate redirects in the browser, so the address right after `goto` may not be the resting one yet:
 * a later redirect fails the next step instead, which no longer has a way out.
 */
async function expectSignedIn(page: Page): Promise<void> {
  expect(page.url(), "signed out: global-setup's session did not reach this page").not.toContain(
    "/login",
  );
  // THE ADDRESS ALONE CANNOT FAIL (#1793): the gate draws the sign-in screen in place, and there is
  // no `/login` address. The sign-in screen has no `main`; the signed-in shell does (#1790).
  await expect(
    page.locator("main"),
    "signed out: the sign-in screen stands where the page should",
  ).toBeVisible({ timeout: 10_000 });
}

test.describe("Questions", () => {
  test("the old workbench deep-link lands on the question screen", async ({ page }) => {
    /* The workbench and its toolbar door left with #1313; the question screen replaced them. A
       bookmark or an old notification that still says ?cleanup=1 lands where Balance asks. */
    await page.goto("/transactions?cleanup=1");
    await expectSignedIn(page);
    await page.waitForURL("**/questions", { timeout: 10_000 });
    // The question screen's title is the page's name.
    await expect(page.getByText("Questions", { exact: true }).first()).toBeVisible({
      timeout: 10_000,
    });
  });
});

test.describe("Manual-account typing", () => {
  test("the add-account form offers the full kind set as her list", async ({ page }) => {
    // THE FORM MOVED OFF /settings. Accounts are kept on the accounts panel now, reached from the
    // user menu — and that menu's trigger carries the USERNAME when there is one, so a plain
    // `/^account$/` finds it on a fresh install and nowhere else.
    await page.goto("/");
    await expectSignedIn(page);
    await page.getByRole("button", { name: AVATAR_NAME }).first().click();
    await page
      .getByRole("menu", { name: /^account$/i })
      .getByRole("menuitem", { name: /^accounts$/i })
      .click();

    // SCOPED TO THE PANEL. Its head action is labelled just "Account" — the same word as the user
    // menu's own trigger — so an unscoped selector matches two buttons on the same page. The panel
    // is a dialog titled "Accounts"; asking inside it is unambiguous.
    const panel = page.getByRole("dialog", { name: /^accounts$/i });
    const addButton = panel.getByRole("button", { name: /^account$/i });
    await expect(addButton).toBeVisible({ timeout: 10_000 });
    await addButton.click();

    // The panel renders the DESIGNED create form, whose kind control is her LIST
    // (`Balance - soortkiezer.dc.html`): five radio rows from the shared constant, the loan or
    // mortgage last (#1021). This asserts what actually RENDERS, which is the half a constant
    // cannot prove, and the count is what catches a kind that stops rendering: four named rows
    // were all this checked while the list held five.
    const kinds = page.getByRole("radiogroup", { name: /^account kind$/i });
    await expect(kinds.getByRole("radio")).toHaveCount(5);
    await expect(kinds.getByRole("radio", { name: /savings account/i })).toBeVisible();
    await expect(kinds.getByRole("radio", { name: /checking account/i })).toBeVisible();
    await expect(kinds.getByRole("radio", { name: /credit card/i })).toBeVisible();
    await expect(kinds.getByRole("radio", { name: /broker account/i })).toBeVisible();
    await expect(kinds.getByRole("radio", { name: /loan or mortgage/i })).toBeVisible();
  });
});
