import { test, expect, type Page } from "@playwright/test";

/**
 * Specs run with the authenticated storageState from global-setup, and the sign-in screen fails
 * them. They used to sign in by hand when they met it, and pass (#1790, as #1745 repaired two
 * other specs): the gate draws that screen in place, at `/`, so the wait for an address without
 * `/login` was over at once, and its card answered `.card`. The sign-in screen has no `main`; the
 * signed-in shell does, so that is what is asked, and each check looks inside it.
 */
async function expectSignedIn(page: Page): Promise<void> {
  expect(page.url(), "signed out: global-setup's session did not reach this page").not.toContain(
    "/login",
  );
  await expect(
    page.locator("main"),
    "signed out: the sign-in screen stands where the dashboard should",
  ).toBeVisible({ timeout: 10_000 });
}

test.describe("Dashboard", () => {
  test("loads and shows KPI cards", async ({ page }) => {
    await page.goto("/");
    await expectSignedIn(page);

    // At least one KPI section should be visible
    await expect(page.locator("main .card").first()).toBeVisible({ timeout: 10_000 });
  });

  test("transactions section is present", async ({ page }) => {
    await page.goto("/");
    await expectSignedIn(page);
    await expect(page.locator("main #transactions")).toBeVisible({ timeout: 10_000 });
  });
});

/**
 * THE FIRST LOAD'S READS, HELD (#2673). Measured on 8 November 2026 on a seeded household: 49
 * requests to /api per cold load, among them the task list twice (two shut import dialogs), the
 * version for a shut menu, and a PUT of the saved filters on every mount. Each was cut at its cause;
 * this keeps the classes from coming back: no address read twice, nothing written by a load, and
 * no more reads than the seeded household made after the cut. 45 after #2673; 41 after #2696, where
 * the foot's three summaries became one answer, the undated dashboard summary the month to date's,
 * and the year-earlier one waits for its comparison. 8 since the board's first reads travel as a
 * bundle too (#2696): auth status and me, the shell's bundles, the update check and the board's;
 * the budget leaves room for one more split of a bundle over two tasks. On a box under load (eight
 * busy cores beside the stack, 22 November 2026) a slow bundle was dropped at 8 s and its reads asked
 * again, 56-61 requests and never quiet in 20 s, and the board's cards left as three or four bundles:
 * the bundle now waits as long as a read, and the board's bundle two frames; 10 there, 9 at rest.
 */
test("the first load reads each address once, writes nothing, and stays under its budget", async ({
  page,
}) => {
  const reads: string[] = [];
  const writes: string[] = [];
  let inFlight = 0;
  let lastChange = Date.now();
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (!url.pathname.startsWith("/api/")) return;
    (request.method() === "GET" ? reads : writes).push(
      `${request.method()} ${url.pathname}${url.search}`,
    );
    inFlight++;
    lastChange = Date.now();
  });
  const settled = () => {
    inFlight--;
    lastChange = Date.now();
  };
  page.on("requestfinished", (r) => new URL(r.url()).pathname.startsWith("/api/") && settled());
  page.on("requestfailed", (r) => new URL(r.url()).pathname.startsWith("/api/") && settled());

  await page.goto("/");
  await expectSignedIn(page);
  await expect
    .poll(() => inFlight === 0 && Date.now() - lastChange > 2_000, { timeout: 20_000 })
    .toBe(true);

  const twice = reads.filter((read, i) => reads.indexOf(read) !== i);
  expect(twice, "an address read twice on one load").toEqual([]);
  expect(writes, "a load that writes").toEqual([]);
  expect(reads.length, `reads: ${reads.join(", ")}`).toBeLessThanOrEqual(10);
});
