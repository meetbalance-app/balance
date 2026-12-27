#!/usr/bin/env node
/**
 * check-off-palette — a colour that is not in the palette does not belong in a component.
 *
 * THE GAP (#737, row 76). `check-token-literals.mjs` catches a literal that EQUALS a token — the
 * duplicate that stops following the token the day it moves. `check-palette.mjs` measures the
 * tokens themselves. Neither looks at the literal that equals nothing: the two greens
 * `#3D6B54` / `#6B8F76` sat in the report builder's paper flow for three weeks, in a comment that
 * said in as many words that they were not in the palette, and no gate said a word. Her ruling
 * of 13 September made them tokens (`--c-income-2`, `--c-income-3`) — so on the tree this gate
 * joined they are ON the palette, and the proof it can fail is any hex, `rgb()` or `hsl()` that
 * equals no token (measured 13 September: three forms in a scratch component, three findings).
 * This is the gate that would have asked the question the day the greens were written.
 *
 * WHAT IT READS. Every hex colour (`#rgb`, `#rrggbb`, `#rrggbbaa`) and every `rgb()` / `rgba()` /
 * `hsl()` / `hsla()` with a NUMERIC first argument, in the TSX and TS under `src/components` and
 * `src/app`, outside comments and outside tests — including a Tailwind arbitrary value such as
 * `bg-[#1F5540]`, which carries the hex inside it. A literal is on the palette when its RGB is a
 * token's `R G B` triplet in `globals.css`. Anything else is a finding.
 *
 * WHAT IT DOES NOT READ, on purpose:
 *   - `rgb(var(--token))` and `hsl(var(...))` — the token form; the first argument is not numeric.
 *   - pure black or pure white at an alpha (`rgb(0 0 0 / 0.2)`, `rgba(255,255,255,.5)`): a shadow,
 *     an overlay or a texture ink over the palette, not a colour of it.
 *   - `url(#id)`, `href="#…"`, `id="…"`: a fragment, not a colour.
 *   - `src/lib/colors.ts`: the deliberate mirror, held to the tokens by check-color-mirror.mjs.
 *   - a colour arriving from data (a category's own hue) or assembled at runtime.
 *
 * ALLOWED FILES carry their reason; EXCEPTIONS carry a date and the question they wait on. An
 * exception is a measurement of a gap, never a preference — one is listed today.
 *
 * Run from `frontend/`:  node scripts/check-off-palette.mjs
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const CSS = "src/app/globals.css";
const ROOTS = ["src/components", "src/app"];

/** `--name: R G B;` — the triplet form this app's tokens use. */
const TOKEN = /--([\w-]+):\s*(\d{1,3})\s+(\d{1,3})\s+(\d{1,3})\s*;/g;
/** `--name: #rrggbb;` — the few tokens that are written as hex. */
const TOKEN_HEX = /--([\w-]+):\s*#([0-9A-Fa-f]{6})\b/g;
const HEX = /#([0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})\b/g;
/** `rgb(12 34 56 …)`, `rgba(12, 34, 56, .5)`, `hsl(210 40% 50%)` — numeric, never `var(`. */
const FUNC =
  /\b(rgba?|hsla?)\(\s*(\d+(?:\.\d+)?)(?:deg)?\s*[, ]\s*(\d+(?:\.\d+)?)%?\s*[, ]\s*(\d+(?:\.\d+)?)%?/g;

const isTest = (p) => /\.test\.(tsx?|mjs)$/.test(p);

/** Files whose job is a colour outside the palette, each with the reason. */
const ALLOWED = new Map([
  [
    "src/app/render/report-pdf/route.ts",
    "PAPER, not a surface: the print sheet is white in both themes, which is the opposite of what a token would do.",
  ],
  [
    "src/app/render/report-template/[sessionId]/report-template-print.tsx",
    "PAPER, for the same reason: the screen overrides reset the page to a white sheet.",
  ],
  [
    "src/app/global-error.tsx",
    "Next's global error boundary renders OUTSIDE the app stylesheet, so its two shadows are inline by necessity.",
  ],
]);

/**
 * Sites that are off the palette today, each a QUESTION with a date — not a preference. An entry
 * is keyed on file + the literal, so a moved or changed colour re-asks.
 */
const EXCEPTIONS = [
  // Empty since 19 September 2026: the map marker's fill (#6f7f6e, asked 13 September) became
  // `--c-income-3` by her ruling, so the one question this list held is answered. A new entry is
  // a new question with a date, never a preference.
];

/**
 * The source with its comments blanked — block and line comments, outside strings, same length
 * and newlines so a finding's line number holds. A trailing `// … (#481)` after code is an issue
 * number, not a three-digit hex, and a regex that only knew whole-line comments reported it.
 */
function strip(src) {
  let out = "";
  let quote = null;
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (quote) {
      out += c;
      if (c === "\\") {
        out += src[++i] ?? "";
        continue;
      }
      if (c === quote) quote = null;
      continue;
    }
    if (c === "/" && src[i + 1] === "*") {
      const end = src.indexOf("*/", i + 2);
      const stop = end === -1 ? src.length : end + 2;
      out += src.slice(i, stop).replace(/[^\n]/g, " ");
      i = stop - 1;
      continue;
    }
    if (c === "/" && src[i + 1] === "/") {
      const end = src.indexOf("\n", i);
      const stop = end === -1 ? src.length : end;
      out += " ".repeat(stop - i);
      i = stop - 1;
      continue;
    }
    if (c === '"' || c === "'" || c === "`") quote = c;
    out += c;
  }
  return out;
}

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx?$/.test(name)) out.push(p);
  }
  return out;
}

const hexToKey = (h) => {
  const six = h.length === 3 ? [...h].map((c) => c + c).join("") : h.slice(0, 6);
  return `${parseInt(six.slice(0, 2), 16)},${parseInt(six.slice(2, 4), 16)},${parseInt(six.slice(4, 6), 16)}`;
};

/** hsl → rgb, the CSS algorithm, rounded the way a token would be written. */
function hslToKey(h, s, l) {
  const sat = s / 100;
  const lig = l / 100;
  const k = (n) => (n + h / 30) % 12;
  const a = sat * Math.min(lig, 1 - lig);
  const f = (n) => lig - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return [f(0), f(8), f(4)].map((v) => Math.round(v * 255)).join(",");
}

const css = readFileSync(CSS, "utf8");
const tokens = new Map();
for (const m of css.matchAll(TOKEN)) {
  const key = `${+m[2]},${+m[3]},${+m[4]}`;
  if (!tokens.has(key)) tokens.set(key, m[1]);
}
for (const m of css.matchAll(TOKEN_HEX)) {
  const key = hexToKey(m[2]);
  if (!tokens.has(key)) tokens.set(key, m[1]);
}
const NEUTRAL = new Set(["0,0,0", "255,255,255"]);

const findings = [];
const excused = [];
let scanned = 0;
for (const root of ROOTS) {
  for (const file of walk(root)) {
    const rel = relative(".", file).replace(/\\/g, "/");
    if (isTest(file) || ALLOWED.has(rel)) continue;
    const lines = strip(readFileSync(file, "utf8")).split("\n");
    lines.forEach((line, i) => {
      const sites = [];
      for (const m of line.matchAll(HEX)) {
        const before = line.slice(Math.max(0, m.index - 6), m.index);
        if (/url\($|href="$/.test(before)) continue; // a fragment id, not a colour
        sites.push({ literal: m[0], key: hexToKey(m[1]), alpha: m[1].length === 8 });
      }
      for (const m of line.matchAll(FUNC)) {
        const key = m[1].startsWith("hsl")
          ? hslToKey(+m[2], +m[3], +m[4])
          : `${Math.round(+m[2])},${Math.round(+m[3])},${Math.round(+m[4])}`;
        const rest = line.slice(m.index + m[0].length, m.index + m[0].length + 12);
        sites.push({ literal: m[0] + "…", key, alpha: /^\s*[,/]/.test(rest) });
      }
      for (const site of sites) {
        scanned++;
        if (tokens.has(site.key)) continue;
        if (site.alpha && NEUTRAL.has(site.key)) continue;
        const ex = EXCEPTIONS.find((e) => e.file === rel && line.includes(e.literal));
        const finding = {
          where: `${rel}:${i + 1}`,
          literal: site.literal,
          src: line.trim().slice(0, 88),
        };
        if (ex) excused.push({ ...finding, ex });
        else findings.push(finding);
      }
    });
  }
}

/* AN EXCEPTION THAT MATCHES NOTHING IS STALE, and stale exceptions are how a list like this
   grows into a second palette: the site moved, the colour changed, and the entry stayed. */
const stale = EXCEPTIONS.filter((e) => !excused.some((x) => x.ex === e));
for (const e of stale) {
  findings.push({
    where: e.file,
    literal: e.literal,
    src: `EXCEPTION WITHOUT A SITE (since ${e.since}) — the literal is gone; take the entry out`,
  });
}

if (findings.length) {
  console.error(`[off-palette] ${findings.length} colour(s) outside the palette in a component:`);
  for (const f of findings) console.error(`  - ${f.where}  ${f.literal}\n      ${f.src}`);
  console.error(
    "\nA component takes its colour from a token (`rgb(var(--token))`, a semantic class, or the\n" +
      "mirror in src/lib/colors.ts). A colour that equals no token belongs to no theme: it stays\n" +
      "put when the palette turns. If it is genuinely hers and not in tokens.css yet, it becomes a\n" +
      "token first — the way the paper flow's two greens did — or an EXCEPTION here with the date\n" +
      "and the question it waits on.",
  );
  process.exit(1);
}

console.log(
  `[off-palette] ${tokens.size} colour token(s); ${scanned} literal(s) read in ${ROOTS.join(" + ")}; ` +
    `none outside the palette` +
    (excused.length ? `, ${excused.length} excused with a date` : ""),
);
for (const [file, why] of ALLOWED) console.log(`  allowed: ${file} — ${why.split(".")[0]}.`);
for (const x of excused)
  console.log(
    `  excused: ${x.where} ${x.literal} — since ${x.ex.since}: ${x.ex.why.split(" — ")[0]}`,
  );
console.log(
  "  NOT READ: rgb(var(--token)); black or white at an alpha (a shadow, a texture); url(#id);\n" +
    "  src/lib/colors.ts (the mirror, held by check-color-mirror.mjs); a colour arriving from data.",
);
