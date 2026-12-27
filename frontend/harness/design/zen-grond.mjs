#!/usr/bin/env node
/**
 * STEP 3 — the card's skin in Zen against its skin in the full state, measured on real pixels.
 *
 * THE STEP IS GONE SINCE 11 SEPTEMBER 2026, by the owner's ruling: rest changes the board's
 * geometry and never its colour, so this tool now measures a pair that is meant to read ZERO.
 * It is kept rather than deleted because zero is the assertion — a step reappearing here is the
 * fault `src/app/rest-changes-no-colour.test.ts` guards from the source side, and this is the
 * browser saying the same thing about pixels. A non-zero dL* is a finding, not a success.
 *
 * The step was deliberately NOT animated (R10b: a transition on a theme-var property holds the old
 * resolved colour). "Not animated" and "not there" look identical in a still, so this reads both
 * states off the running board and prints the pair.
 *
 * Run from `frontend/`:  node harness/design/zen-grond.mjs
 */
import { chromium } from "playwright";
import { loadConfig } from "./config.mjs";
import { openApp } from "./render.mjs";

const cfg = await loadConfig();
const browser = await chromium.launch();

const lum = ([r, g, b]) =>
  [r, g, b]
    .map((c) => c / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
    .reduce((a, c, i) => a + c * [0.2126, 0.7152, 0.0722][i], 0);
/* CIE L*, because the question is "can the eye see the step" and luminance ratio flatters a pair
   of near-identical light greys. dL* of ~1 is one just-noticeable difference. */
const Lstar = (rgb) => {
  const y = lum(rgb);
  return y > 0.008856 ? 116 * Math.cbrt(y) - 16 : 903.3 * y;
};

const read = (page) =>
  page.evaluate(() => {
    const card = document.querySelector("[data-masonry] .card");
    const cs = getComputedStyle(card);
    const px = (v) => (v.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);
    return {
      ground: px(cs.backgroundColor),
      border: px(cs.borderTopColor),
      shadow: cs.boxShadow === "none" ? "none" : cs.boxShadow.slice(0, 40),
      height: Math.round(card.getBoundingClientRect().height),
    };
  });

for (const theme of ["light", "dark"]) {
  const page = await openApp(browser, { ...cfg, colorScheme: theme }, { theme });
  await page.waitForTimeout(800);
  const zenSwitch = page
    .locator('button[aria-label*="Detail op het dashboard"], button[aria-label*="Detail on the"]')
    .first();

  const resting = await page.evaluate(() => document.documentElement.dataset.rest === "on");
  if (resting) {
    await zenSwitch.click();
    await page.waitForTimeout(1100);
  }
  const full = await read(page);
  await zenSwitch.click();
  await page.waitForTimeout(1100);
  const zen = await read(page);
  await zenSwitch.click();
  await page.waitForTimeout(400);

  const dL = Math.abs(Lstar(zen.ground) - Lstar(full.ground));
  console.log(`\n${theme}`);
  console.log(
    `  full   ground rgb(${full.ground})  L* ${Lstar(full.ground).toFixed(2)}  border rgb(${full.border})  shadow ${full.shadow}`,
  );
  console.log(
    `  zen    ground rgb(${zen.ground})  L* ${Lstar(zen.ground).toFixed(2)}  border rgb(${zen.border})  shadow ${zen.shadow}`,
  );
  console.log(
    `  step   dL* ${dL.toFixed(2)}   ${dL >= 1 ? "visible (>= 1 JND)" : "BELOW ONE JND — the step is not there"}`,
  );
  console.log(`  height ${full.height}px -> ${zen.height}px`);
  await page.context().close();
}
await browser.close();
console.log("");
