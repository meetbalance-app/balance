#!/usr/bin/env node
/**
 * THE RESTING SHAPES, PRINTED — every `data-vorm` card in Zen, with its own bottom edge in view.
 *
 * The two things the owner reads off these cannot be computed: whether the 17px reads as SEATED
 * rather than cut off or adrift, and whether Vermogen's line rests on the text or floats beside
 * it. Both are judgements about a distance in context, which is what a number cannot carry.
 *
 * So each card is captured whole with a margin of the board around it, at 2x, in both themes —
 * the margin matters, because "seated" is a relationship to the edge and a tight crop hides it.
 *
 * Run from `frontend/`:  node harness/design/vorm-afdruk.mjs [outDir]
 */
import { mkdirSync } from "node:fs";
import { chromium } from "playwright";
import { loadConfig } from "./config.mjs";
import { openApp } from "./render.mjs";

const OUT = process.argv[2] ?? "harness-out/vorm";
const cfg = await loadConfig();
mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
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

  const count = await page.locator("[data-vorm]").count();
  for (let i = 0; i < count; i++) {
    /* SCROLLED INTO VIEW FIRST, THEN MEASURED. The masonry cards sit ~2100px down a 1000px
       viewport, so a clip computed before scrolling falls outside the image entirely. Measuring
       after the scroll is what keeps the box and the capture describing the same thing. */
    await page.locator("[data-vorm]").nth(i).scrollIntoViewIfNeeded();
    /* 1600, not 350. A chart's entrance animation opens a clip-path over roughly 1,5s, and a
       capture taken inside it photographs a plot a fifth of its width while every DOM
       measurement — svg, wrapper, path bounding box — reads full, because a clip changes none of
       them. That cost half an hour of chasing a regression that was the camera. */
    await page.waitForTimeout(1600);
    const c = await page.evaluate((n) => {
      const node = [...document.querySelectorAll("[data-vorm]")][n];
      const card = node.closest(".card");
      const box = card.getBoundingClientRect();
      const r = node.getBoundingClientRect();
      const head = card.querySelector("h2, h3, .label-micro, p");
      return {
        vorm: node.dataset.vorm,
        name: (head?.textContent ?? "card").trim().slice(0, 24),
        card: { x: box.x, y: box.y, w: box.width, h: box.height },
        seat: Math.round(box.bottom - r.bottom),
        shape: { w: Math.round(r.width), h: Math.round(r.height) },
      };
    }, i);

    /* 22px of board on every side. The shape's distance from its card's bottom edge is the whole
       question, and a crop that ends at the card makes that edge the frame — which is exactly the
       comparison the print is meant to allow. */
    const pad = 22;
    const vp = page.viewportSize();
    const x = Math.max(0, c.card.x - pad);
    const y = Math.max(0, c.card.y - pad);
    const slug = `${String(i + 1)}-${c.name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "")}`;
    await page.screenshot({
      path: `${OUT}/${slug}-${theme}.png`,
      clip: {
        x,
        y,
        width: Math.min(c.card.w + pad * 2, vp.width - x),
        height: Math.min(c.card.h + pad * 2, vp.height - y),
      },
    });
    console.log(
      `  ${slug}-${theme}  ${c.vorm.padEnd(12)} shape ${c.shape.w}x${c.shape.h}  seat ${c.seat}px  card ${Math.round(c.card.h)}px`,
    );
  }

  await page.context().close();
}
await browser.close();
console.log(`[vorm-afdruk] → ${OUT}`);
