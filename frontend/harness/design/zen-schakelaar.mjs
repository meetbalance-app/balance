#!/usr/bin/env node
/**
 * EVERY CARD THROUGH THE SWITCH — a frame-by-frame sample of what actually moves when Zen goes on.
 *
 * The complaint this answers is "the whole board stutters", and a stutter is not a slow animation:
 * it is a value that sits still and then jumps. So this samples each card's box on every animation
 * frame across the transition and reports, per card, the BIGGEST single-frame change — in height,
 * in width, and for the shape it carries. A smooth 560ms collapse moves a few pixels per frame; a
 * jump moves tens in one.
 *
 * It measures and does not judge. One card was already found and fixed this way — Vermogen's line
 * held 172px for ~700ms and then jumped 213px in a frame, because `CardDetail` collapses a ROW and
 * that column sat in a horizontal one. Whether the other nine share that fault or have their own
 * is the question, and one card's answer is not nine cards' answer.
 *
 * Run from `frontend/`:  node harness/design/zen-schakelaar.mjs
 */
import { chromium } from "playwright";
import { loadConfig } from "./config.mjs";
import { openApp } from "./render.mjs";

/**
 * A JUMP IS A MOVE WITH FLAT NEIGHBOURS, not merely a big one.
 *
 * The first version of this took the largest single-frame delta and called anything over 12px a
 * jump. That cannot tell a discontinuity from a steep curve, and `--ease` is
 * `cubic-bezier(.33,1,.68,1)` — an ease-OUT, so it spends its opening frames moving several times
 * faster than its average. Measured on Terugkerend's bar: deltas of 20.6, 37.1, 17.0 on
 * consecutive frames. The 37 was reported as a jump for two rounds; it is the curve doing exactly
 * what it was chosen to do.
 *
 * So a frame is a jump when it moves far AND its neighbours do not: a real discontinuity is
 * surrounded by stillness, because everything else has already finished or not yet begun. The
 * ratio is what separates them, and the absolute floor only keeps sub-pixel noise out.
 */
const JUMP = 12;
/** How many times its neighbours a frame must move before it stops being part of a curve. */
const JUMP_RATIO = 3;

const cfg = await loadConfig();
const browser = await chromium.launch();
const page = await openApp(browser, { ...cfg, colorScheme: "light" }, { theme: "light" });
await page.waitForTimeout(1200);

const zen = page
  .locator('button[aria-label*="Detail op het dashboard"], button[aria-label*="Detail on the"]')
  .first();
if (await page.evaluate(() => document.documentElement.dataset.rest === "on")) {
  await zen.click();
  await page.waitForTimeout(1400);
}

for (const dir of ["in", "out"]) {
  await page.evaluate(() => {
    /* Sampled on rAF rather than on a timer: a jump is a one-frame event, and anything coarser
       averages it away into the animation it is hiding in. */
    window.__f = [];
    const t0 = performance.now();
    const tick = () => {
      const snap = [];
      for (const card of document.querySelectorAll(".card")) {
        const r = card.getBoundingClientRect();
        const shape = card.querySelector("[data-vorm]");
        const s = shape ? shape.getBoundingClientRect() : null;
        const head = card.querySelector("h2, h3, .label-micro, p");
        snap.push({
          name: (head?.textContent ?? "?").trim().slice(0, 22),
          h: r.height,
          w: r.width,
          sw: s ? s.width : null,
        });
      }
      window.__f.push({ t: performance.now() - t0, snap });
      if (performance.now() - t0 < 1500) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
  await zen.click();
  await page.waitForTimeout(1700);

  const frames = await page.evaluate(() => window.__f);
  const names = frames[0].snap.map((c) => c.name);
  const rows = names.map((name, i) => {
    /* Per property, the biggest delta whose NEIGHBOURS are still — that is the discontinuity.
       The neighbour is the larger of the frame before and the frame after, so a peak in the
       middle of a curve is judged against the curve and not against a lull. */
    const worstOf = (pick) => {
      const d = [];
      for (let f = 1; f < frames.length; f++) {
        const a = frames[f - 1].snap[i];
        const b = frames[f].snap[i];
        d.push(a && b && pick(a) != null && pick(b) != null ? Math.abs(pick(b) - pick(a)) : 0);
      }
      let best = 0;
      let when = 0;
      for (let f = 0; f < d.length; f++) {
        const around = Math.max(d[f - 1] ?? 0, d[f + 1] ?? 0);
        const isolated = d[f] >= JUMP && d[f] >= Math.max(around * JUMP_RATIO, JUMP);
        if (isolated && d[f] > best) {
          best = d[f];
          when = frames[f + 1].t;
        }
      }
      return { best, when };
    };
    const H = worstOf((c) => c.h);
    const W = worstOf((c) => c.w);
    const S = worstOf((c) => c.sw);
    return { name, dh: H.best, dw: W.best, ds: S.best, at: S.when || H.when };
  });

  console.log(`\n  ── ${dir === "in" ? "into Zen" : "out of Zen"} ──`);
  console.log(
    `  ${"card".padEnd(24)} ${"height".padStart(8)} ${"width".padStart(8)} ${"shape".padStart(8)}   verdict`,
  );
  for (const r of rows) {
    const worst = Math.max(r.dh, r.dw, r.ds);
    const verdict =
      worst < JUMP
        ? "smooth"
        : r.ds >= JUMP && r.ds >= r.dh
          ? `SHAPE JUMPS ${r.ds.toFixed(0)}px at ${r.at.toFixed(0)}ms`
          : `JUMPS ${worst.toFixed(0)}px`;
    console.log(
      `  ${r.name.padEnd(24)} ${r.dh.toFixed(1).padStart(8)} ${r.dw.toFixed(1).padStart(8)} ${r.ds.toFixed(1).padStart(8)}   ${verdict}`,
    );
  }
}
await browser.close();
console.log("");
