import { test, expect } from "@playwright/test";

// Authenticated journeys use the storageState captured by global-setup (the config default).

test.describe("Data export", () => {
  test("an authenticated user can download the full data bundle", async ({ page }) => {
    // ADR-0022: `/settings` redirects to the first topic, and the export link is on System.
    await page.goto("/settings/system");
    const link = page.locator('a[href$="/system/export/data"]');
    await expect(link.first()).toBeAttached({ timeout: 15_000 });

    const [download] = await Promise.all([page.waitForEvent("download"), link.first().click()]);
    // A real file with a sensible name was produced.
    expect(download.suggestedFilename()).toMatch(/\.json$/);
    const stream = await download.createReadStream();
    let bytes = 0;
    for await (const chunk of stream) bytes += chunk.length;
    expect(bytes).toBeGreaterThan(0);
  });
});

test.describe("Data export is gated", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("the export endpoint refuses an unauthenticated request", async ({ request }) => {
    const res = await request.get("/api/v1/system/export/data");
    expect([401, 403]).toContain(res.status());
  });
});
