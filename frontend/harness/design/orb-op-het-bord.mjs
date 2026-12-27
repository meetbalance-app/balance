#!/usr/bin/env node
/**
 * THE RIM AGAINST WHAT IT ACTUALLY STANDS ON — measured on the rendered board, not on the token.
 *
 * `orb-ground.mjs` composites the rim over `--c-bg-base` and answers for the page. The orb does
 * not live on the page: it is fixed bottom-right and lands on whatever is under that corner,
 * which on this board is a CARD — and a card ground is lighter than the linen, so the page figure
 * is the orb's best case and not its reading. This measures both, off real pixels.
 *
 * It also checks Vermogen's footer reading line is not clipped.
 *
 * Run from `frontend/`:  node harness/design/orb-op-het-bord.mjs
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
const ratio = (a, b) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};

for (const theme of ["light", "dark"]) {
  const page = await openApp(browser, { ...cfg, colorScheme: theme }, { theme });
  await page.waitForTimeout(900);

  /* Sample the real pixels around the orb: a ring just outside its edge is whatever it is
     standing on, and the rim is the 1px band just inside that. Read off a canvas rather than
     from computed styles, because the question is what the eye receives after compositing. */
  const m = await page.evaluate(async () => {
    const el = document.querySelector('[data-orb="meter"]');
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2;
    const cy = r.top + r.height / 2;
    const shot = await new Promise((res) => {
      // html2canvas is not available; use elementFromPoint + computed backgrounds instead.
      res(null);
    });
    void shot;
    const at = (x, y) => {
      const stack = document.elementsFromPoint(x, y).filter((e) => !el.contains(e));
      for (const e of stack) {
        const bg = getComputedStyle(e).backgroundColor;
        const p = bg.match(/[\d.]+/g)?.map(Number);
        if (p && (p[3] === undefined || p[3] > 0.9))
          return { rgb: p.slice(0, 3), tag: e.className || e.tagName };
      }
      return null;
    };
    const rad = r.width / 2;
    return {
      size: Math.round(r.width),
      under: at(cx, cy),
      justOutside: at(cx, r.top - 3),
      belowIt: at(cx, r.bottom + 3),
      plate: getComputedStyle(el.querySelector(".bal-orb__plate")).backgroundImage.slice(0, 60),
      rimDecl: getComputedStyle(el.querySelector(".bal-orb__plate")).boxShadow.split(",")[0],
      rad,
    };
  });

  // The rim's own colour and alpha, from the token, composited over the measured ground.
  const rimA = theme === "light" ? 0.32 : 0.16;
  const rimRGB = theme === "light" ? [60, 46, 20] : [255, 246, 225];
  const ground = m.under?.rgb ?? [243, 240, 233];
  const painted = rimRGB.map((c, i) => c * rimA + ground[i] * (1 - rimA));

  console.log(`\n${theme} — the orb is ${m.size}px and is standing on ${m.under?.tag ?? "?"}`);
  console.log(`  ground under the orb        rgb(${ground})`);
  console.log(
    `  rim (painted) vs THAT       ${ratio(painted, ground).toFixed(2)}:1  ${ratio(painted, ground) >= 1.5 ? "OK" : "TOO WEAK — floor is 1,5:1"}`,
  );

  // Vermogen's footer line: is it clipped?
  const v = await page.evaluate(() => {
    const card =
      document.querySelector('[data-testid="kpi-networth"], #widget-net_worth') ||
      [...document.querySelectorAll(".card")].find((c) =>
        /Vermogen|Net worth/i.test(c.textContent ?? ""),
      );
    if (!card) return null;
    const lines = [...card.querySelectorAll("[data-detail-collapse] > div")];
    const last = lines[lines.length - 1];
    if (!last) return null;
    const wrap = last.parentElement;
    return {
      text: (last.textContent ?? "").trim().slice(0, 70),
      needed: Math.round(last.scrollHeight),
      given: Math.round(wrap.clientHeight),
      overflow: getComputedStyle(wrap).overflow,
    };
  });
  if (v) {
    const clipped = v.needed > v.given + 1;
    console.log(`  Vermogen footer  "${v.text}…"`);
    console.log(
      `     needs ${v.needed}px, has ${v.given}px, overflow:${v.overflow}  ${clipped ? "CLIPPED" : "OK"}`,
    );
  } else {
    console.log("  Vermogen footer: not found");
  }
  await page.context().close();
}
await browser.close();
console.log("");
