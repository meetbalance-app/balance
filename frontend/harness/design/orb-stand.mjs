#!/usr/bin/env node
/**
 * THE ORB 'STAND', PRINTED — the ladder, the seven states, the three sizes and the sweep, in
 * light and dark, at 2x.
 *
 * It renders the REAL stylesheet. `balance-orb.css` and the `--orb-*` / `--t-*` tokens are read
 * off disk and inlined, so what comes out is the shipped object rather than a drawing of it —
 * which is the whole difference between a screenshot that proves something and one that agrees
 * with whoever made it. The markup below is the same tree `balance-orb.tsx` renders.
 *
 * Run from `frontend/`:  node harness/design/orb-stand.mjs [outDir]
 */
import { readFileSync, mkdirSync } from "node:fs";
import { chromium } from "playwright";

const OUT = process.argv[2] ?? "harness-out/orb-stand";
const GLOBALS = readFileSync("src/app/globals.css", "utf8");
const ORB_CSS = readFileSync("src/components/dashboard/orb/balance-orb.css", "utf8");

/** Lift a brace-balanced block out of the stylesheet by its selector. */
function block(css, selector) {
  const at = css.indexOf(selector + " {");
  if (at < 0) throw new Error(`no ${selector} in globals.css`);
  let depth = 0;
  for (let i = css.indexOf("{", at); i < css.length; i++) {
    if (css[i] === "{") depth++;
    else if (css[i] === "}" && --depth === 0) return css.slice(at, i + 1);
  }
  throw new Error(`unterminated ${selector}`);
}

/** Only the custom properties — the rest of `:root` is Tailwind's business, not the orb's. */
function vars(text) {
  return [...text.matchAll(/^\s*(--[\w-]+)\s*:\s*([^;]+);/gm)]
    .map((m) => `  ${m[1]}: ${m[2]};`)
    .join("\n");
}

const ROOT = vars(block(GLOBALS, ":root"));
const DARK = vars(block(GLOBALS, ".dark"));

const orb = (n, { role = "meter", state = "rust", size, label } = {}) => `
  <figure class="cell">
    <button class="bal-orb" data-orb="${role}" data-state="${state}"
            style="--orb-n:${n}${size ? `;--orb-size:${size}px` : ""}">
      <span class="bal-orb__plate">
        <i class="bal-orb__shadow"></i><i class="bal-orb__needle"></i><i class="bal-orb__dot"></i>
      </span>
    </button>
    <figcaption>${label ?? n}</figcaption>
  </figure>`;

const LADDER = [100, 82, 64, 40, 18, 0];
const STATES = [
  ["rust", "Normaal"],
  ["rust", "Hover"],
  ["rust", "Indrukken"],
  ["denkt", "Denkt"],
  ["inzicht", "Inzicht"],
  ["gedimd", "Gedimd"],
];

const page = (
  theme,
) => `<!doctype html><meta charset="utf-8"><html class="${theme === "dark" ? "dark" : ""}"><head><style>
:root {
${ROOT}
}
.dark {
${DARK}
}
${ORB_CSS}
body {
  margin: 0; padding: 34px 38px;
  background: rgb(var(--c-bg-base)); color: rgb(var(--c-text-primary));
  font: 400 12px/1.5 ui-sans-serif, system-ui, sans-serif;
  width: 760px; box-sizing: border-box;
}
h1 { font-size: 15px; font-weight: 600; margin: 0 0 4px }
h2 { font-size: 10px; letter-spacing: .09em; text-transform: uppercase;
     color: rgb(var(--c-text-muted)); font-weight: 600; margin: 26px 0 12px }
.row { display: flex; align-items: flex-end; gap: 26px; flex-wrap: wrap }
.cell { margin: 0; display: flex; flex-direction: column; align-items: center; gap: 8px }
figcaption { font-size: 10px; color: rgb(var(--c-text-muted)); font-variant-numeric: tabular-nums }
/* The two touch states cannot be hovered in a still, so they are forced for the print. */
#hover .bal-orb { transform: translateY(-2px) }
#hover .bal-orb__shadow { width: calc(var(--orb-length) * .82); filter: blur(calc(var(--orb-blur) * .78)) }
#press .bal-orb { transform: scale(.97) }
#press .bal-orb__needle { height: calc(var(--orb-needle-h) - 2px); box-shadow: none }
#press .bal-orb__shadow { width: calc(var(--orb-length) * .64); filter: blur(calc(var(--orb-blur) * .61)) }
</style></head><body>
<h1>orb &middot; Stand &mdash; ${theme}</h1>
<div>de lengte van de schaduw is de meting</div>

<h2>De ladder &middot; op ware grootte, 52</h2>
<div class="row">${LADDER.map((n) => orb(n)).join("")}</div>

<h2>De zeven staten &middot; n=64</h2>
<div class="row">
  ${STATES.map(([st, label], i) => {
    const id = i === 1 ? ' id="hover"' : i === 2 ? ' id="press"' : "";
    return `<span${id}>${orb(64, { state: st, label })}</span>`;
  }).join("")}
  ${orb(64, { role: "besturing", size: 34, label: "Open &middot; 34" })}
</div>

<h2>Drie maten, drie rollen (R25)</h2>
<div class="row">
  ${orb(64, { label: "52 &middot; meter" })}
  ${orb(64, { role: "besturing", size: 34, label: "34 &middot; besturing" })}
  ${orb(65, { role: "merk", size: 22, label: "22 &middot; merk" })}
</div>
</body></html>`;

const sweep = (
  theme,
) => `<!doctype html><html class="${theme === "dark" ? "dark" : ""}"><head><style>
:root {
${ROOT}
}
.dark {
${DARK}
}
${ORB_CSS}
body { margin:0; padding:30px; background:rgb(var(--c-bg-base)); width:420px;
       font:400 11px/1.5 ui-sans-serif, system-ui, sans-serif; color:rgb(var(--c-text-muted)) }
.row { display:flex; align-items:center; gap:30px }
.bal-orb__shadow { animation-play-state: paused !important }
</style></head><body>
<div class="row">
  ${[0, 0.25, 0.5, 0.75]
    .map(
      (
        d,
      ) => `<figure class="cell" style="margin:0;display:flex;flex-direction:column;align-items:center;gap:8px">
    <button class="bal-orb" data-orb="meter" data-state="denkt" style="--orb-n:64">
      <span class="bal-orb__plate"><i class="bal-orb__shadow" style="animation-delay:-${d * 2.6}s"></i><i class="bal-orb__needle"></i><i class="bal-orb__dot"></i></span>
    </button>
    <figcaption>${Math.round(d * 2.6 * 10) / 10}s</figcaption>
  </figure>`,
    )
    .join("")}
</div>
<div style="margin-top:14px">Denkt &mdash; de schaduw veegt 16&deg; heen en weer in 2,6s. De l&eacute;ngte blijft.</div>
</body></html>`;

mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch();
for (const theme of ["light", "dark"]) {
  const ctx = await browser.newContext({ deviceScaleFactor: 2, colorScheme: theme });
  const p = await ctx.newPage();
  await p.setContent(page(theme), { waitUntil: "load" });
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${OUT}/stand-${theme}.png`, fullPage: true });

  await p.setContent(sweep(theme), { waitUntil: "load" });
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${OUT}/sweep-${theme}.png`, fullPage: true });
  await ctx.close();
  console.log(`[orb-stand] ${theme} → ${OUT}/stand-${theme}.png, ${OUT}/sweep-${theme}.png`);
}
await browser.close();
