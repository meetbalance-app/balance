/**
 * The brand bar and the page content stand on ONE left line — with a scrollbar and without it.
 *
 * The bar is outside the scroll container and the page content is inside it, and both centre a
 * 1300px column with `mx-auto`. That is two columns centred in two different widths the moment a
 * classic scrollbar takes its 15px out of the scroller, and the result is a page that slides left
 * under a bar that does not move. It went unseen for a week because every render on this box has
 * overlay scrollbars, which cost nothing.
 *
 * Run:  node harness/design/check-column-alignment.mjs [path]     (default /help)
 */
import { chromium } from "playwright";

import { loadConfig } from "./config.mjs";
import {
  withClassicScrollbar,
  withoutClassicScrollbar,
  CLASSIC_SCROLLBAR_PX,
} from "./scrollbar.mjs";

const TOLERANCE_PX = 0.5;
const path = process.argv[2] || "/help";

const cfg = await loadConfig();
const browser = await chromium.launch();
const ctx = await browser.newContext({
  storageState: cfg.storageState,
  viewport: { width: 1920, height: 1080 },
});
const page = await ctx.newPage();
await page.goto(cfg.appUrl + path, { waitUntil: "networkidle" });
await page.waitForTimeout(2000);

const columns = () =>
  page.evaluate(() => {
    const left = (el) => (el ? Number(el.getBoundingClientRect().x.toFixed(2)) : null);
    const header = document.querySelector("header");
    return {
      bar: left(header?.querySelector('[class*="max-w-[1300px]"]')),
      pageColumn: left(document.querySelector('main [class*="max-w-[1300px]"]')),
      gutter: getComputedStyle(document.querySelector("main")).scrollbarGutter,
    };
  });

const rows = [];
const before = await columns();
rows.push(["no scrollbar (overlay, or none)", before]);

const applied = await withClassicScrollbar(page);
await page.waitForTimeout(300);
rows.push([`classic ${CLASSIC_SCROLLBAR_PX}px scrollbar`, await columns()]);
await withoutClassicScrollbar(page);
await browser.close();

console.log(`[column] ${path} at 1920 — scrollbar-gutter: ${before.gutter}`);
let failed = 0;
for (const [label, r] of rows) {
  if (r.bar === null || r.pageColumn === null) {
    console.log(`  ${label}: could not find both columns — is there a session? (README, trap 4)`);
    failed++;
    continue;
  }
  const shift = Number((r.pageColumn - r.bar).toFixed(2));
  const ok = Math.abs(shift) <= TOLERANCE_PX;
  if (!ok) failed++;
  console.log(
    `  ${ok ? "ok  " : "FAIL"} ${label.padEnd(34)} bar=${r.bar}  page=${r.pageColumn}  shift=${shift}px`,
  );
}
if (!applied.applied) {
  console.log(`  note: the classic-scrollbar condition was not applied (${applied.reason})`);
  failed++;
}
if (failed) {
  console.log(
    "\nThe two columns do not stand on one line. `scrollbar-gutter: stable` alone does NOT fix this —" +
      "\nit makes the inset permanent rather than symmetric. `stable both-edges` does.",
  );
  process.exit(1);
}
console.log("OK — the bar and the page column stand on one line in both conditions.");
