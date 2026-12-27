/**
 * One card, both documents, side by side — the tool for the differences the pairing cannot judge.
 *
 * `audit.mjs` compares a fixed set of structural parts and is right about most cards, but a card
 * whose head is bespoke (the KPI zone above all) resolves its "reading line" to a different
 * element on each side, and then every property of that part reports a difference that is really
 * one mispairing wearing fifteen hats. This prints the actual painted rows of one card in reading
 * order, so the structure can be read rather than inferred.
 *
 * Usage, from `frontend/`:
 *   PLAYWRIGHT_BROWSERS_PATH=./.playwright-browsers node harness/design/card.mjs "Vermogen" [theme]
 */
import { chromium } from "playwright";
import { loadConfig } from "./config.mjs";
import { openApp } from "./render.mjs";
import { probeAndCards } from "./probe.mjs";
import { PAGE_CARDS, rowsInside } from "./surfaces.mjs";

const wanted = process.argv[2] ?? "Vermogen";
const theme = process.argv[3] ?? "light";
const cfg = loadConfig();
const browser = await chromium.launch();

async function rowsOf(page) {
  await page.mouse.move(0, 0);
  await page.evaluate(() => document.activeElement?.blur?.());
  await page.waitForTimeout(250);
  const { rows, cards } = await probeAndCards(page, PAGE_CARDS);
  const norm = (s) => (s ?? "").toLowerCase().replace(/[^a-z0-9]/g, "");
  const card = cards.find((c) => norm(c.title).includes(norm(wanted)));
  if (!card) return [`no card titled ${wanted} — titles: ${cards.map((c) => c.title).join(" / ")}`];
  return rowsInside(rows, card)
    .sort((a, b) => a.y - b.y || a.x - b.x)
    .map((r) => {
      const rel = `${Math.round(r.y - card.y)},${Math.round(r.x - card.x)}`;
      const type = [r.fs, r.fw, r.ff?.slice(0, 9), r.color].filter(Boolean).join(" ");
      const box = [
        r.bg && `bg ${r.bg}`,
        r.radius && `r ${r.radius}`,
        r.pad && `p ${r.pad}`,
        r.borderTop && `bt ${r.borderTop}`,
        r.icon && `icon ${r.icon.w}x${r.icon.h}`,
      ]
        .filter(Boolean)
        .join(" ");
      return `${rel.padEnd(9)} ${String(Math.round(r.w)).padStart(4)}x${String(Math.round(r.h)).padEnd(3)} ${type} ${box} ${r.text ? `"${r.text.slice(0, 44)}"` : ""}`;
    });
}

const ref = await browser.newPage({ viewport: cfg.viewport });
await ref.goto(cfg.refHtmlUrl, { waitUntil: "networkidle" });
await ref.waitForTimeout(900);
await ref.evaluate(
  (t) => {
    for (const el of document.querySelectorAll("[data-th]")) el.setAttribute("data-th", t);
  },
  theme === "dark" ? "donker" : "licht",
);
const refRows = await rowsOf(ref);

const app = await openApp(browser, cfg, { theme });
const appRows = await rowsOf(app);

console.log(`REFERENCE — ${wanted} (${theme})`);
for (const l of refRows) console.log("  " + l);
console.log(`\nAPP — ${wanted} (${theme})`);
for (const l of appRows) console.log("  " + l);

await browser.close();
