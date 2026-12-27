#!/usr/bin/env node
/**
 * THE SHAPE LINE — every `onder` shape sits 17px from its OWN card's bottom edge, and cards that
 * share a bottom edge therefore share their line.
 *
 * WHY THIS IS A HARNESS GATE AND NOT A STATIC ONE. The 17px is a rendered property: masonry cards
 * have different heights in three columns, a reader may have hidden four of them, and which cards
 * end up sharing a bottom edge is a fact about the board as drawn rather than about the registry.
 * A static check could only ever confirm the attribute is present, which `check-vorm.mjs` already
 * does. This one measures what the reader sees.
 *
 * `naast` IS EXCLUDED, and that follows from the axis rather than being an exception to it. The
 * 17px belongs to `onder`: cards line up because their shapes sit on the bottom. Vermogen's line
 * sits on the TEXT, so it has no bottom-edge shape to line up with — it measures 34px, which is
 * its card's own padding and not a seat. Measuring it against a rule that does not govern it
 * would report a fault that is the design working.
 *
 * Run from `frontend/`:  node harness/design/vorm-lijn.mjs
 */
import { chromium } from "playwright";
import { loadConfig } from "./config.mjs";
import { openApp } from "./render.mjs";

const SEAT = 17;
/** A pixel of slack. Sub-pixel layout and a fractional card height can land 17 on 16.98. */
const SLACK = 1;

const cfg = await loadConfig();
const browser = await chromium.launch();
const findings = [];
let measured = 0;

for (const theme of ["light", "dark"]) {
  const page = await openApp(browser, { ...cfg, colorScheme: theme }, { theme });
  await page.waitForTimeout(800);

  const zen = page
    .locator('button[aria-label*="Detail op het dashboard"], button[aria-label*="Detail on the"]')
    .first();
  if (!(await page.evaluate(() => document.documentElement.dataset.rest === "on"))) {
    await zen.click();
    await page.waitForTimeout(1300);
  }

  const shapes = await page.evaluate(() =>
    [...document.querySelectorAll("[data-vorm]")].map((el) => {
      const card = el.closest(".card");
      const c = card.getBoundingClientRect();
      const r = el.getBoundingClientRect();
      const head = card.querySelector("h2, h3, .label-micro, p");
      return {
        tokens: el.dataset.vorm.trim().split(/\s+/),
        name: (head?.textContent ?? "?").trim().slice(0, 26),
        seat: c.bottom - r.bottom,
        /* Rounded to the pixel: two cards "share a bottom edge" when they are on the same row of
           the board, and a fractional grid can put the same row a third of a pixel apart. */
        bottom: Math.round(c.bottom),
      };
    }),
  );

  for (const s of shapes) {
    if (!s.tokens.includes("onder")) continue;
    measured += 1;
    if (Math.abs(s.seat - SEAT) > SLACK) {
      findings.push({
        theme,
        what: `${s.name} sits ${s.seat.toFixed(1)}px from its card's bottom, not ${SEAT}`,
      });
    }
  }

  /* THE ROW CHECK. Cards sharing a bottom edge share their shape line — that is the whole visible
     effect, and the only place a difference can be seen. Grouped by the card's bottom rather than
     by column index, because "the same row" is a fact about where the cards ended up. */
  const rows = new Map();
  for (const s of shapes) {
    if (!s.tokens.includes("onder")) continue;
    if (!rows.has(s.bottom)) rows.set(s.bottom, []);
    rows.get(s.bottom).push(s);
  }
  for (const [bottom, group] of rows) {
    if (group.length < 2) continue;
    const seats = group.map((g) => g.seat);
    const spread = Math.max(...seats) - Math.min(...seats);
    if (spread > SLACK) {
      findings.push({
        theme,
        what:
          `cards sharing bottom y=${bottom} disagree by ${spread.toFixed(1)}px: ` +
          group.map((g) => `${g.name} ${g.seat.toFixed(1)}`).join(", "),
      });
    }
  }
  await page.context().close();
}
await browser.close();

if (findings.length === 0) {
  console.log(
    `[vorm-lijn] ${measured} \`onder\` shape(s) across both themes, every one seated at ${SEAT}px; ` +
      `no two cards sharing a bottom edge disagree. \`naast\` excluded by rule.`,
  );
  process.exit(0);
}
console.error(`[vorm-lijn] ${findings.length} finding(s):\n`);
for (const f of findings) console.error(`  - [${f.theme}] ${f.what}`);
console.error(
  `\nThe seat is a property of \`onder\`: the shape sits at the bottom of its own card, ${SEAT}px in.` +
    `\nCards that share a bottom edge then share their line, which is the effect the rule is for.` +
    `\nIf a shape measures its card's padding instead, its marker is probably on the wrong element —` +
    `\nthe shape is whatever stays in rest, including an axis under a chart.\n`,
);
process.exit(1);
