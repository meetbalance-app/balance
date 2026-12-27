import { expect, test } from "@playwright/test";

/**
 * A NARROW PHONE'S PAGE FILLS ITS SCREEN AND NEVER SCROLLS SIDEWAYS.
 *
 * A foldable's outer screen is narrower than most phones (WebKit's table for one such phone: 382 ×
 * 580-618 portrait, 594 × 368-406 sideways), and a page that falls short of the right or bottom
 * edge shows the browser's own colour there. The shell's html and body must cover the viewport at
 * every one of these widths, and no element may push the page wider than the screen. CSS sizes,
 * not devices.
 */

for (const [w, h] of [
  [382, 618],
  [466, 678],
  [594, 406],
  [669, 902],
  // Playwright's own "iPhone 16 Pro" viewport.
  [402, 681],
] as const) {
  for (const path of ["/", "/transactions", "/insights"]) {
    test(`${w}×${h}: ${path} fills the screen and does not scroll sideways`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: h });
      await page.goto(path);
      await page.waitForLoadState("networkidle").catch(() => {});
      const m = await page.evaluate(() => {
        const de = document.documentElement;
        const html = de.getBoundingClientRect();
        const body = document.body.getBoundingClientRect();
        return {
          iw: window.innerWidth,
          ih: window.innerHeight,
          sw: de.scrollWidth,
          html: [html.width, html.height],
          body: [body.width, body.height],
        };
      });
      expect(m.sw, "the page scrolls sideways").toBeLessThanOrEqual(m.iw);
      expect(m.html[0]).toBeGreaterThanOrEqual(m.iw - 0.5);
      expect(m.html[1]).toBeGreaterThanOrEqual(m.ih - 0.5);
      expect(m.body[0]).toBeGreaterThanOrEqual(m.iw - 0.5);
      expect(m.body[1]).toBeGreaterThanOrEqual(m.ih - 0.5);
    });
  }
}
