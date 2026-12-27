import { test, expect, type Page } from "@playwright/test";

/**
 * Specs run with the authenticated storageState from global-setup, and the sign-in screen fails
 * them (#1790, as #1745 repaired two other specs). The first test took a password field on a
 * `/login` address as a pass and the second skipped on one, so a run whose session never arrived
 * came back green. The gate draws the sign-in screen in place, and it has no `main`; the signed-in
 * shell does, so that is what is asked.
 *
 * 15s, not the default 5: Settings is the heaviest surface in the app — twenty topics, several of
 * them lazily chunked — and preflight runs this suite beside a full backend test run and a
 * production build. This is patience for a loaded machine, not a weaker assertion: the surface
 * still has to appear, and the test still fails if it never does.
 */
async function expectSignedIn(page: Page): Promise<void> {
  expect(page.url(), "signed out: global-setup's session did not reach this page").not.toContain(
    "/login",
  );
  await expect(
    page.locator("main"),
    "signed out: the sign-in screen stands where settings should",
  ).toBeVisible({ timeout: 15_000 });
}

test.describe("Settings page", () => {
  test("settings page loads", async ({ page }) => {
    await page.goto("/settings");
    await expectSignedIn(page);

    // We are actually on /settings and its content rendered. The page is built from SectionCards
    // (h2/h3 headings), not a single h1.
    expect(page.url()).toContain("/settings");
    await expect(page.locator("main").locator("h2, h3").first()).toBeVisible({ timeout: 15_000 });
  });
});

/**
 * NAVIGATION BETWEEN TOPICS, and it is here because it broke once in a way nothing caught.
 *
 * `/settings` became twenty routes with a sidebar of links. Handing a section's card-head action
 * up to the page head through lifted state made every render schedule another state update — JSX
 * is a new object each time — and React then never reached a stable state. Nothing crashed,
 * nothing logged, the page painted at 60fps and the RSC request for the next topic returned 200.
 * But a navigation is a transition, and a transition cannot commit while the tree it is leaving
 * keeps scheduling work: clicking a second topic did nothing, and after that NO link anywhere in
 * the app navigated either.
 *
 * A unit test cannot see this — it needs a real router and a real transition. So it lives here,
 * and it asserts the two things that were false: a second hop lands, and settings can be left.
 */
test.describe("Settings topics navigate", () => {
  /* FIVE WAITS AT 15s IS 75s OF PATIENCE, and the default budget is 30. This test really does
     need it: settings is the heaviest surface in the app, it is entered once and then hopped
     across three times, and preflight runs this beside a production build and the backend suite.
     Declaring the timeout is what the budget gate asks for instead of shaving the waits down to
     where a loaded machine loses the race. */
  test.describe.configure({ timeout: 120_000 });

  test("a second hop lands, and the way out of settings still works", async ({ page }) => {
    await page.goto("/settings");
    await expectSignedIn(page);

    // /settings is a doorway: it resolves to the first topic.
    await expect(page).toHaveURL(/\/settings\/[a-z-]+$/, { timeout: 15_000 });

    // FIRST HOP — this one worked even when the bug was live, so it proves nothing on its own.
    await page.locator('a[href="/settings/sync"]').click();
    await expect(page).toHaveURL(/\/settings\/sync$/, { timeout: 15_000 });

    // SECOND HOP — this is the one that froze. Sync hands an action up to the page head; before
    // the portal it was that hand-up that wedged the router on arrival.
    await page.locator('a[href="/settings/crypto"]').click();
    await expect(page).toHaveURL(/\/settings\/crypto$/, { timeout: 15_000 });

    // AND OUT AGAIN: the freeze was not confined to settings — it took the whole app with it.
    await page.locator('header a[href="/insights"], nav a[href="/insights"]').first().click();
    await expect(page).toHaveURL(/\/insights$/, { timeout: 15_000 });
  });
});
