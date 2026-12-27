#!/usr/bin/env node
/**
 * THE PLATE AGAINST THE GROUND IT STANDS ON — her question of 16 August, measured.
 *
 * "Meet de plaat tegen de grond waar hij op staat" — the centre of the plate and the page ground
 * must differ in lightness for real, and the rim has to carry that difference where the gradient
 * does not. Her floor: if the rim in light comes in under 1,5:1 against the linen, say so.
 *
 * Run from `frontend/`:  node harness/design/orb-ground.mjs
 */
import { readFileSync } from "node:fs";

const CSS = readFileSync("src/app/globals.css", "utf8");

function block(sel) {
  const at = CSS.indexOf(sel + " {");
  let d = 0;
  for (let i = CSS.indexOf("{", at); i < CSS.length; i++) {
    if (CSS[i] === "{") d++;
    else if (CSS[i] === "}" && --d === 0) return CSS.slice(at, i + 1);
  }
}
const tok = (sel, name) => {
  const m = new RegExp(`${name}:\\s*([^;]+);`).exec(block(sel));
  return m ? m[1].trim() : null;
};
const rgb = (t) => t.split(/\s+/).map(Number);
/** WCAG relative luminance, then the ratio the whole question is asked in. */
const lum = ([r, g, b]) =>
  [r, g, b]
    .map((c) => c / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
    .reduce((a, c, i) => a + c * [0.2126, 0.7152, 0.0722][i], 0);
const ratio = (a, b) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};
/** An rgba() over an opaque ground, so a rim's real contrast is measured and not its nominal one. */
const over = (fg, alpha, bg) => fg.map((c, i) => c * alpha + bg[i] * (1 - alpha));

const rimOf = (sel) => {
  const m = /rgba?\(([\d\s,.]+)\)/.exec(tok(sel, "--orb-box") ?? "");
  if (!m) return null;
  const p = m[1].split(",").map((s) => Number(s.trim()));
  return { rgb: p.slice(0, 3), a: p[3] ?? 1 };
};

for (const [theme, sel] of [
  ["light", ":root"],
  ["dark", ".dark"],
]) {
  const ground = rgb(tok(sel, "--c-bg-base") ?? tok(":root", "--c-bg-base"));
  const centre = rgb(tok(":root", "--orb-plate-lit"));
  const edge = rgb(tok(":root", "--orb-plate-rim"));
  const rim = rimOf(sel) ?? rimOf(":root");
  const rimPainted = over(rim.rgb, rim.a, ground);

  const cg = ratio(centre, ground);
  const eg = ratio(edge, ground);
  const rg = ratio(rimPainted, ground);
  const verdict = rg >= 1.5 ? "OK" : "TOO WEAK — her floor is 1,5:1";

  console.log(`\n${theme}   ground rgb(${ground})`);
  console.log(`  plate centre vs ground   ${cg.toFixed(2)}:1`);
  console.log(`  plate edge   vs ground   ${eg.toFixed(2)}:1`);
  console.log(`  rim (painted) vs ground  ${rg.toFixed(2)}:1   ${verdict}`);
}
console.log("");
