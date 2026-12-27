#!/usr/bin/env node
/**
 * The meniscus, measured on the RENDERED layer — her ruling of 13 September 2026.
 *
 * ── WHY THIS IS NOT IN check-grond.mjs ────────────────────────────────────────────────────────
 *
 * Her two gates went to two different places, and the split is hers: "de lijn blijft de rand" is
 * arithmetic — `2.178 * a` against the line alpha — and needs no raster, so it stays in the push
 * gate. "Nooit terugstijgen" is about the BLUR, and a model of the blur measures the formula
 * rather than the drawing. It has to be read off the layer.
 *
 * And a layer needs a browser, which a push gate should not need. Her words: "een curve die twee
 * keer per jaar verandert, hoort geen push tegen te houden." So this runs by hand, beside the other
 * design probes, and prints numbers a person reads.
 *
 * ── WHAT IT MEASURES, AND WHY THE MODEL IS NOT ENOUGH ─────────────────────────────────────────
 *
 * Measured 12 September 2026: the erf model in `check-grond.mjs` agrees with the rendered layer in
 * light (0.753 against 0.754) and does NOT in dark (0.751 against 0.822). Dark's alphas are small
 * enough — the body is 2.24%, which is 5.7 of 255 — that the raster rounds the stack up twice, once
 * when each layer is rasterised and again after the blur. A fraction measured on a model at those
 * alphas describes the model.
 *
 * That is also why the peak ratio is PRINTED here rather than asserted anywhere: her 0.75 was a
 * consequence written as a requirement, and she withdrew it as a gate on 13 September. What is
 * asserted is what survives the raster: the peak lies under the line, and the wash never rises
 * again on the way in.
 *
 * Run from `frontend/`:  node harness/design/grond-meniscus.mjs
 */
import { chromium } from "playwright";

import {
  INK,
  LEFT_FRACTION,
  RUNGS,
  WIDTH_BANDS,
  layersFor,
  solveShape,
  yOf,
} from "../../scripts/grond-ladder.mjs";

/** One cell is enough: the alphas do not vary across the ladder, only the shape does. */
const RUNG = RUNGS[0];
const BAND = WIDTH_BANDS[0];
/** Her own section through the figure. */
const X = 610;
/** Far enough in that both bands are long gone — the wide one is 110 across, blurred at sigma 26. */
const DEPTH = 220;

const bottom = Math.round(LEFT_FRACTION * RUNG * 10) / 10;
const P = solveShape(bottom, BAND.pillX);
const yAt = (x) => yOf(P, bottom, x);
/* The normal pointing INTO the fill, so the walk is perpendicular to the figure rather than
   vertical: a wash along a bend is not the same thickness read straight down. */
const slope = (yAt(X + 0.5) - yAt(X - 0.5)) / 1;
const nx = slope / Math.hypot(1, slope);
const ny = -1 / Math.hypot(1, slope);
const inward = ny > 0 ? [nx, ny] : [-nx, -ny];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 400, height: 300 } });
await page.setContent("<body></body>");

const rows = [];
let failed = false;
for (const theme of ["light", "dark"]) {
  const layer = layersFor(RUNG, theme, BAND.pillX);
  const uri = layer.slice(layer.indexOf('url("') + 5, layer.indexOf('")'));
  await page.evaluate(
    async ({ uri, h }) => {
      const img = new Image();
      await new Promise((ok, no) => {
        img.onload = ok;
        img.onerror = () => no(new Error("the layer did not decode — a raw # in the data URI?"));
        img.src = uri;
      });
      const canvas = document.createElement("canvas");
      canvas.width = 1220;
      canvas.height = h;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(img, 0, 0, 1220, h);
      const data = ctx.getImageData(0, 0, 1220, h).data;
      // Straight out of the ALPHA channel, so nothing is assumed about how it composites.
      window.__alphaAt = (x, y) => data[(Math.round(y) * 1220 + Math.round(x)) * 4 + 3] / 255;
    },
    { uri, h: RUNG + 200 },
  );
  const at = (d) =>
    page.evaluate(([x, y]) => window.__alphaAt(x, y), [X + inward[0] * d, yAt(X) + inward[1] * d]);

  // One pixel in, so the 1px line itself is not in the sample.
  const peak = await at(1.5);
  const line = Number(INK[theme].line.match(/[\d.]+(?=\))/)[0]);
  let rose = null;
  let previous = peak;
  let floor = peak;
  for (let d = 2; d <= DEPTH; d += 2) {
    const value = await at(d);
    // One 8-bit step is 0.39pp; anything smaller than that is the raster's own noise.
    if (value > previous + 1 / 255 + 1e-9) {
      rose = d;
      break;
    }
    previous = value;
    floor = value;
  }
  const ok = peak < line && rose === null;
  if (!ok) failed = true;
  rows.push({ theme, peak, line, rose, floor, ok });
}
await browser.close();

console.log("[meniscus] measured on the rendered layer, alpha channel, perpendicular at x=610\n");
console.log("  theme   peak     line    peak/line   falls away to 220px   body at 220px");
for (const r of rows) {
  console.log(
    `  ${r.theme.padEnd(7)} ${(r.peak * 100).toFixed(2).padStart(5)}%  ` +
      `${(r.line * 100).toFixed(1).padStart(5)}%  ${(r.peak / r.line).toFixed(3).padStart(9)}   ` +
      `${(r.rose === null ? "yes" : `NO, rises at ${r.rose}px`).padEnd(20)}  ${(r.floor * 100).toFixed(2)}%`,
  );
}
console.log(
  "\n  The ratio is printed, not judged: her 0.75 was a consequence written as a requirement and\n" +
    "  she withdrew it as a gate on 13 September. What is held here is what survives the raster —\n" +
    "  the peak stays under the line, and the wash never rises again on the way in.",
);

if (failed) {
  console.error("\n[meniscus] FAILED — see the row(s) above.");
  process.exit(1);
}
console.log("\n[meniscus] OK — both themes.");
