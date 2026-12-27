#!/usr/bin/env node
/**
 * check-category-labelling — a categorical mark must carry a name.
 *
 * This gate exists because of a SCOPE DEFINITION, not an exception. WCAG's 3:1 bar
 * for non-text contrast applies to graphical objects that carry meaning **with no
 * textual alternative**. A categorical slot in a donut that has a label or a legend
 * beside it has one, so the applicable requirement is the label — not the fill
 * ratio.
 *
 * That scope is only honest while the label is guaranteed. Measured on the shipped
 * tokens, `--c1..--c4` do not clear 3:1 against most grounds — light `--c3` runs
 * 2.50-3.17 depending on the surface, and `--c4` 1.21-1.53 — so if the naming ever
 * silently disappears, the marks become unidentifiable and nothing else would catch
 * it. The old arrangement carried this as two standing "direct-labelling exceptions"
 * (light `--c4`, dark `--c1`) that nothing enforced. Defining the scope and enforcing
 * the label takes the exception count from two to ZERO.
 *
 * WHAT COUNTS AS A NAME. Four shapes ship today and all four are legitimate; a gate
 * that recognised only `<Legend>` would report three false failures:
 *
 *   1. a recharts `<Legend>`                       — no surface ships one today
 *   2. `LabelList` / `label=` on the mark          — assistant-chat-panel
 *   3. hand-drawn `<text>` beside the mark         — cashflow-waterfall
 *   4. a sibling list of swatch + name             — report-print-document, and the
 *                                                    reason `CategorySwatch` exists
 *
 * A file that paints with the categorical ladder and shows none of the four fails.
 *
 * Exit 1 on findings, 0 on pass. stdlib only, no deps.
 */
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve, relative } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(HERE, "../src");

/**
 * Painting with the categorical ladder. `getCategoryColor` and the identity helpers
 * resolve INTO the ladder, so a call site never has to name `--c1` to be covered.
 */
const PAINTS =
  /\b(categoryFill|CATEGORY_MUTED_PALETTE|CAT_PALETTE|getCategoryColor|assignSeriesIdentities|assignSeriesColors|CATEGORY_NEUTRAL)\b/;

/**
 * Does this file draw marks at all, or does it only reference the palette?
 *
 * Both halves are load-bearing. Recharts is the common case, but `cashflow-waterfall`
 * hand-rolls its bars as `<rect>` inside a bare `<svg>` — an earlier version of this
 * gate keyed on recharts alone and SKIPPED it silently, which is worse than not
 * checking at all: it reported "all surfaces named" while one was never looked at.
 */
const DRAWS_MARKS =
  /from "recharts"|<(Pie|Bar|Area|Line|Radar|Scatter|Treemap|RadialBar|Cell)\b|<(rect|circle|path|polyline)\b/;

/** The four naming shapes, in the order they are explained above. */
const NAMES = [
  { what: "a recharts <Legend>", re: /<Legend\b/ },
  { what: "LabelList / label= on the mark", re: /<LabelList\b|\blabel=\{|\blabel="/ },
  { what: "hand-drawn <text>", re: /<text\b/ },
  { what: "a swatch+name list", re: /<CategorySwatch\b|catName\(|category_name|\bname\b\s*:/ },
];

/**
 * Files that paint but are NOT chart surfaces — pickers, mappings, the palette module
 * itself. They hand a colour to something else; the something else is what this gate
 * measures. Kept as a predicate rather than a path list so a new picker is covered.
 */
const NOT_A_SURFACE = /\/(lib|hooks)\/|categories-section|series-identity|category-texture/;

const files = [];
(function walk(dir) {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const full = resolve(dir, e.name);
    if (e.isDirectory()) walk(full);
    else if (/\.tsx?$/.test(e.name) && !/\.test\./.test(e.name)) files.push(full);
  }
})(SRC);

const findings = [];
const notes = [];
let surfaces = 0;

for (const file of files.sort()) {
  const src = readFileSync(file, "utf8");
  if (!PAINTS.test(src)) continue;
  const rel = relative(SRC, file);
  if (NOT_A_SURFACE.test("/" + rel)) continue;
  if (!DRAWS_MARKS.test(src)) continue;
  surfaces++;
  const found = NAMES.filter((n) => n.re.test(src));
  if (found.length === 0) {
    findings.push(
      `${rel}: paints with the categorical ladder but shows no name for the marks.\n` +
        `        A categorical slot is exempt from the 3:1 fill bar ONLY because a label or\n` +
        `        legend carries its identity (see design-system.md). Without one, light --c3\n` +
        `        renders at 2.50-3.17:1 and --c4 at 1.21-1.53:1 with nothing to read instead.\n` +
        `        Add a <Legend>, a LabelList, a <text> label, or a swatch+name list.`,
    );
  } else {
    notes.push(`${rel} — ${found.map((f) => f.what).join(", ")}`);
  }
}

if (findings.length) {
  console.error(`[category-labelling] ${findings.length} categorical surface(s) with no name:`);
  for (const f of findings) console.error(`  - ${f}`);
  process.exit(1);
}
console.log(`[category-labelling] all ${surfaces} categorical chart surface(s) name their marks`);
console.log(
  "  NIET GEDEKT: this reads the TSX for a name beside each mark. Whether the name is the RIGHT\n" +
    "  one, whether it is legible against its mark, and any chart drawn from data at runtime\n" +
    "  rather than declared in the source, are all outside it.",
);
for (const n of notes) console.log(`  ${n}`);
console.log(
  `  why this gate exists: the 3:1 non-text bar applies to graphics with NO textual\n` +
    `  alternative. A named categorical slot has one, so the label IS the requirement —\n` +
    `  which is only true while it is guaranteed. This replaces two unenforced\n` +
    `  "direct-labelling exceptions" with zero.`,
);
