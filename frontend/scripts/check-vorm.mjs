#!/usr/bin/env node
/**
 * R17's `data-vorm` — ONE SHAPE PER CARD, and the grammar that makes that checkable.
 *
 * A resting card keeps exactly one thing that is not words: the shape that gives its answer form.
 * `data-vorm` marks it. The attribute is a TOKEN LIST and not a single value, which is the part
 * that was being misread — "one shape per card" is not "one token per card":
 *
 *     shape      exactly one, required   lijn · staven · deel · baan · ringen
 *     placement  zero or one             onder · naast
 *     width      zero or one             kort
 *
 * So `baan onder kort` is one shape stated on three axes, and `lijn deel` is two shapes fighting.
 * Only the second is a finding.
 *
 * `naast` DOES NOT TAKE PART IN THE SHAPE LINE, and that follows from the axis rather than being
 * an exception to it. The 17px is a property of `onder`: cards that share a bottom edge share
 * their shape line because their shapes sit on the bottom. Vermogen's line sits on the TEXT, so
 * it has no bottom-edge shape to line up with — measured at 34px, which is its card's own padding
 * and not a seat. The per-row gate, when it is built, must skip `naast` entirely rather than
 * measure it against a rule that does not govern it.
 *
 * PLACEMENT IS ITS OWN AXIS, and the two values are not interchangeable. `onder` is the masonry
 * mechanic: the shape sits at the bottom, 17px from the card's own edge, and cards sharing a
 * bottom edge line up. `naast` exists for exactly one card — Vermogen — because a wide band card
 * is two columns rather than a stack: its line goes in the right half, fills the inner height,
 * and takes NEITHER the 17px nor the 66px clamp. Applying the `onder` rules to it put a hairline
 * across the full width with a gap above it, which reads as a second card edge.
 *
 * WHAT THIS GATE DOES NOT DO, deliberately: it does not check that an `onder` shape sits 17px
 * from its card's bottom edge. That is a RENDERED property — masonry cards have different heights in three
 * columns, so the strip only exists where cards share a bottom edge, and only a browser knows
 * which cards those are on a board the reader may have half hidden. It lives in the harness
 * (`npm run design:vorm`) where it can measure per row.
 *
 * Run from `frontend/`:  node scripts/check-vorm.mjs
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOT = "src";
const SHAPES = ["lijn", "staven", "deel", "baan", "ringen"];
const PLACEMENT = ["onder", "naast"];
const WIDTH = ["kort"];

/**
 * PEILINGEN IS EXEMPT, AND THE REASON IS NAMED HERE RATHER THAN LEFT AS A SILENT SKIP.
 *
 * The gauges card IS the shape: four cells with a bar each, no head, and no answer line for a
 * shape to hang under. A `data-vorm` on it would be a fifth shape beside the four already there.
 * An exemption a reader can find is a decision; an exemption that only exists as an absence is
 * a hole nobody can tell from an oversight.
 */
const EXEMPT = new Map([
  [
    "kpi-hero.tsx:stats",
    "Peilingen IS the shape — four cells with a bar each, no head to hang one under",
  ],
]);

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) out.push(p);
  }
  return out;
}

const findings = [];
let marked = 0;

for (const file of walk(ROOT)) {
  const src = readFileSync(file, "utf8");
  for (const m of src.matchAll(/data-vorm="([^"]*)"/g)) {
    const line = src.slice(0, m.index).split("\n").length;
    const tokens = m[1].trim().split(/\s+/).filter(Boolean);
    const shapes = tokens.filter((t) => SHAPES.includes(t));
    const unknown = tokens.filter(
      (t) => !SHAPES.includes(t) && !PLACEMENT.includes(t) && !WIDTH.includes(t),
    );
    if (shapes.length !== 1) {
      findings.push({
        file,
        line,
        why:
          shapes.length === 0
            ? `no shape token — one of ${SHAPES.join(" · ")} is required`
            : `${shapes.length} shape tokens (${shapes.join(", ")}) — a card has one shape`,
      });
    }
    if (unknown.length) {
      findings.push({ file, line, why: `unknown token(s): ${unknown.join(", ")}` });
    }
    if (tokens.filter((t) => PLACEMENT.includes(t)).length > 1) {
      findings.push({ file, line, why: "more than one placement token" });
    }
    if (shapes.length === 1 && !unknown.length) marked += 1;
  }
}

if (findings.length === 0) {
  console.log(
    `[vorm] ${marked} card shape(s) marked, each with exactly one shape token; ` +
      `${EXEMPT.size} named exemption(s).`,
  );
  for (const [where, why] of EXEMPT) console.log(`       exempt: ${where} — ${why}`);
  process.exit(0);
}

console.error(`[vorm] ${findings.length} finding(s):\n`);
for (const f of findings) console.error(`  - ${f.file}:${f.line}  ${f.why}`);
console.error(
  [
    "",
    "data-vorm is a token list. Exactly one SHAPE, optionally a placement, optionally a width:",
    "",
    `  shape      ${SHAPES.join(" · ")}`,
    `  placement  ${PLACEMENT.join(" · ")}`,
    `  width      ${WIDTH.join(" · ")}`,
    "",
    '  data-vorm="baan onder kort"   one shape, stated on three axes   OK',
    '  data-vorm="lijn deel"         two shapes competing              finding',
    "",
  ].join("\n"),
);
process.exit(1);
