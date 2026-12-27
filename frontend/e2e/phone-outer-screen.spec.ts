import { expect, test } from "@playwright/test";

/**
 * A FOLDABLE'S OUTER SCREEN GETS THE SAME PHONE SHELL AS EVERY OTHER PHONE.
 *
 * Safari keeps its own controls (back, reader, new tab, tabs) in a column beside the page there,
 * and the page cannot put anything in that column or tell that it is there: no web API reaches
 * the system's or the browser's controls, and no reliable signal names the screen. So the shell
 * does not try: one tab bar along the bottom, full width, and content that keeps the width the
 * browser gives it. WebKit's CSS viewport sizes for such a screen: 382 × 580 upright, 594 × 368
 * sideways; and 385 × 571 for one of two windows side by side on the inner screen, which gets the
 * same shell. CSS sizes, not devices; this file runs in the `phone` project (touch).
 */

for (const [w, h] of [
  [382, 580],
  [594, 368],
  [385, 571],
] as const) {
  test(`${w}×${h}: one tab bar along the bottom, no side rail, content at full width`, async ({
    page,
  }) => {
    test.setTimeout(60_000);
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    const tabs = page.getByRole("button", { name: /^(Dashboard|Transactions|Settings)$/ });
    await expect(tabs).toHaveCount(3, { timeout: 15_000 });

    const m = await page.evaluate(() => {
      const navs = [...document.querySelectorAll("nav")]
        .map((n) => n.getBoundingClientRect())
        .filter((r) => r.width > 0 && r.height > 0)
        .map((r) => ({ l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height }));
      const main = document.querySelector("main")?.getBoundingClientRect();
      return {
        iw: window.innerWidth,
        ih: window.innerHeight,
        sw: document.documentElement.scrollWidth,
        navs,
        mainWidth: main?.width ?? 0,
      };
    });
    expect(m.sw, "the page scrolls sideways").toBeLessThanOrEqual(m.iw);
    // No navigation stands as a column: every visible nav is wider than it is tall.
    for (const n of m.navs) expect(n.w, "a nav stands as a column").toBeGreaterThan(n.h);
    // The tab bar spans the screen at its bottom edge.
    const bar = m.navs.find((n) => n.b >= m.ih - 1);
    expect(bar, "no tab bar at the bottom").toBeTruthy();
    expect(bar!.w).toBeGreaterThanOrEqual(m.iw - 1);
    // The content column takes the full width the browser hands the page.
    expect(m.mainWidth).toBeGreaterThanOrEqual(m.iw - 1);
  });
}
