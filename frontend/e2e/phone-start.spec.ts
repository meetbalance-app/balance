import { test, expect } from "@playwright/test";

/**
 * THE START SCREENS ON A PHONE (#1595). Below 768 px the app mounts a shell of its own
 * (`auth-gate.tsx` → `MobileAppShell`): a header with the brand, a tab bar of three, and its own
 * screen for each start route. No desktop run reaches it, so this file runs in the `phone`
 * project of `playwright.config.ts` (a Pixel 7) and in no other.
 *
 * `/insights` is the phone's Reports screen until a phone design of its own arrives
 * (`mobile-shell.tsx`), so the title it shows is "Reports".
 */
const STARTS = [
  { path: "/", title: "Your overview" },
  { path: "/transactions", title: "Transactions" },
  { path: "/insights", title: "Reports" },
  { path: "/settings", title: "Settings" },
];

for (const start of STARTS) {
  test(`${start.path} opens in the phone shell`, async ({ page }) => {
    test.setTimeout(60_000);
    await page.goto(start.path);
    // The brand button that scrolls a screen back to the top belongs to the phone header alone.
    const brand = page.getByRole("button", { name: "Scroll to top" });
    await expect(brand).toBeVisible({ timeout: 15_000 });
    // The tab bar: three tabs in this order, and no Reports tab (#644).
    const dashboardTab = page.getByRole("button", { name: "Dashboard", exact: true });
    const tabBar = page.getByRole("navigation").filter({ has: dashboardTab });
    await expect(tabBar.getByRole("button")).toHaveText(["Dashboard", "Transactions", "Settings"]);
    // The screen the shell mounts for this route, by its own title.
    const title = page.locator("main").getByText(start.title, { exact: true }).first();
    await expect(title).toBeVisible({ timeout: 15_000 });
  });
}
