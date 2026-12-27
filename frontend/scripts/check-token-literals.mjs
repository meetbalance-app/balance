#!/usr/bin/env node
/**
 * check-token-literals — her R4: a token beats a literal.
 *
 * "Een token verslaat een mock." A hex written into a component that happens to equal a token's
 * value is the SECOND of the two reverse-defect forms named at the top of `check-css-shadowed.mjs`
 * — a value that wins where the token should. It is the one of the three that is decidable from
 * source, because it is decidable BY VALUE: parse the tokens, then look for a literal that equals
 * one.
 *
 * WHY IT MATTERS MORE THAN IT LOOKS. A duplicate is not wrong today — it renders the same colour.
 * It is wrong the moment the token moves, and then it is wrong SILENTLY and in one theme only:
 * the token turns for dark, the literal does not, and the element quietly stops belonging to the
 * palette. That is the shape the whole design programme started with, and no palette gate can see
 * it, because a palette gate measures what the tokens say.
 *
 * HER OWN COUNT, from `regels.json` R4: five hardcoded hexes in her ijkpunt, all five the ORB
 * GOLD, plus one hardcoded font-family. Her G1 spells out the fix and the reason — the gold is the
 * SAME in both themes, and that is a decision nobody could see while it lived as five loose hex
 * values in twelve places. Naming it `--orb-1` … `--orb-5` is what makes the decision visible.
 * Ours carried three of those five, because her CSS was vendored as her CSS.
 *
 * WHAT IT READS. Every `#rrggbb` in the TSX and CSS under `src`, outside comments, against every
 * `R G B` token in `globals.css`. Comments are excluded because a token's own definition names its
 * hex right beside it — twenty-six of the first forty-four findings were exactly that, and a gate
 * that flags a definition's own documentation gets switched off.
 *
 * WHAT IT CANNOT SEE, so a green run is not read as more than it is:
 *   - a literal that does NOT match a token. That is a colour outside the palette, which is a
 *     different rule (`check-palette.mjs`) and a different question.
 *   - `rgb()`, `hsl()` and three-digit hex forms. Only the six-digit hex is matched, because that
 *     is the form our source and her handoff actually use.
 *   - a colour assembled at runtime, or one arriving from data.
 *   - a duplicated SPACING or SIZE token. The same argument applies to `--r2` against a literal
 *     `9px`, and it is not checked here: px literals are far more often a one-off measurement
 *     than a duplicated token, so the signal-to-noise is nothing like colour's.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const CSS = "src/app/globals.css";
const ROOT = "src";

/** `--name: R G B;` — the triplet form this app's tokens use. */
const TOKEN = /--([\w-]+):\s*(\d{1,3})\s+(\d{1,3})\s+(\d{1,3})\s*;/g;
const HEX = /#([0-9A-Fa-f]{6})\b/g;

/** A test may name a concrete value on purpose: the value IS the fixture. */
const isTest = (p) => /\.test\.(tsx?|mjs)$/.test(p);

/**
 * Files allowed to duplicate a token, each for a reason that is written down and gated elsewhere.
 *
 * A list rather than a pattern, because an exemption that matches by shape grows silently — and
 * this one has to not, since it is the whole surface the rule protects.
 */
const ALLOWED = new Map([
  [
    "src/lib/colors.ts",
    "the DELIBERATE mirror: SVG, Recharts, canvas and the PDF finisher cannot follow CSS custom " +
      "properties, so this file carries the palette as literals on purpose. It is not unguarded — " +
      "check-color-mirror.mjs fails the build when it drifts from globals.css, which is the same " +
      "guarantee this gate gives everywhere else, by a route that suits a file whose entire job " +
      "is to be a copy.",
  ],
  [
    "src/app/render/report-pdf/route.ts",
    "PAPER, not a surface: this route prints a PDF, where white is the sheet the ink lands on " +
      "and does not belong to either theme. It has to stay white when the app is dark, which is " +
      "the opposite of what following a token would do.",
  ],
  [
    "src/app/render/report-template/[sessionId]/report-template-print.tsx",
    "PAPER, for the same reason as the PDF route above: the print stylesheet resets the page to " +
      "a white sheet, and a themed token there would tint the paper.",
  ],
]);

function strip(src) {
  return src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.(tsx?|css)$/.test(name)) out.push(p);
  }
  return out;
}

const tokens = new Map();
for (const m of readFileSync(CSS, "utf8").matchAll(TOKEN)) {
  const key = `${+m[2]},${+m[3]},${+m[4]}`;
  if (!tokens.has(key)) tokens.set(key, m[1]);
}

const findings = [];
let scanned = 0;
for (const file of walk(ROOT)) {
  if (isTest(file)) continue;
  if (ALLOWED.has(relative(".", file).replace(/\\/g, "/"))) continue;
  const lines = strip(readFileSync(file, "utf8")).split("\n");
  lines.forEach((line, i) => {
    for (const m of line.matchAll(HEX)) {
      scanned++;
      const h = m[1];
      const key = `${parseInt(h.slice(0, 2), 16)},${parseInt(h.slice(2, 4), 16)},${parseInt(h.slice(4, 6), 16)}`;
      const token = tokens.get(key);
      if (!token) continue;
      findings.push({
        where: `${relative(".", file)}:${i + 1}`,
        hex: `#${h}`,
        token,
        src: line.trim().slice(0, 88),
      });
    }
  });
}

if (findings.length) {
  console.error(`[token-literals] ${findings.length} literal(s) duplicating a token's value:`);
  for (const f of findings) {
    console.error(`  - ${f.where}  ${f.hex} == --${f.token}\n      ${f.src}`);
  }
  console.error(
    "\nWrite `rgb(var(--token))`. It renders the same colour today, which is exactly the danger:\n" +
      "the day the token moves, the literal does not follow — silently, and usually in one theme\n" +
      "only, so the element stops belonging to the palette without anything failing.",
  );
  process.exit(1);
}

console.log(
  `[token-literals] ${tokens.size} colour token(s), ${scanned} literal(s) in source; none ` +
    `duplicates a token`,
);
for (const [file, why] of ALLOWED) console.log(`  allowed: ${file} — ${why.split(".")[0]}.`);
console.log(
  "  her R4: a token beats a literal. This is the one form of 'a rule that wins where it should\n" +
    "  lose' that source can decide — by VALUE. The other two are named at the top of\n" +
    "  check-css-shadowed.mjs, one covered by check-css-overrides and one only by measuring.",
);
