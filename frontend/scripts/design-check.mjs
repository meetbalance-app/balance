#!/usr/bin/env node
/**
 * design-check — run EVERY design gate and report EVERY result.
 *
 * This replaces a `&&`-chain. The chain short-circuited: `check-palette` failing meant
 * `check-amount-sign`, `check-css-overrides` and `check-color-mirror` never ran, so their
 * findings stayed invisible for exactly as long as the palette was red — which is during a
 * palette redesign, the one time all four matter at once. A redesign then lands one fix at
 * a time, each run revealing the next gate's complaints, instead of showing the whole
 * surface up front.
 *
 * The gates are independent by construction and read different things — the tokens, the
 * TSX, the CSS rules, the TS mirror — so there is no ordering dependency to preserve and
 * no reason for one to hide another.
 *
 * Exit code is 1 if ANY gate failed, 0 when every gate that ran passed. A gate that exits 66 had
 * nothing to read on this box and is listed NOT RUN, never PASS (#1592). Each gate's own
 * stdout/stderr is streamed through unchanged so a green run still shows its work.
 *
 * Each gate also has its own npm script (`design:palette`, `design:amount-sign`,
 * `design:overrides`, `design:mirror`) for iterating on one at a time. Those entries are
 * load-bearing, not convenience: this file resolves the gate paths dynamically, so without
 * them `knip` sees four unreferenced scripts and fails the dead-code stage.
 */
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));

/** Each gate, with what it reads — so a reader can see why one cannot substitute for another. */
const GATES = [
  { script: "check-palette.mjs", reads: "the tokens in globals.css" },
  { script: "check-amount-sign.mjs", reads: "the TSX — amount signs and the U+2212 glyph" },
  { script: "check-css-overrides.mjs", reads: "CSS rules that repaint a colour utility" },
  { script: "check-color-mirror.mjs", reads: "src/lib/colors.ts against the tokens" },
  { script: "check-amount-tabular.mjs", reads: "the TSX — every amount's digit-width guarantee" },
  {
    script: "check-category-labelling.mjs",
    reads: "the TSX — every categorical mark carries a name",
  },
  {
    script: "check-caption-figures.mjs",
    reads: "the TSX — a 10.5px amount is sans, never the serif",
  },
  {
    script: "check-reading-line-point.mjs",
    reads: "the TSX — a trimmed reading line keeps the figure it is about",
  },
  {
    script: "check-i18n-placeholders.mjs",
    reads: "the TSX against en.json — every {placeholder} is filled at the call site",
  },
  {
    script: "check-raw-error-text.mjs",
    reads: "the TSX — the backend's own diagnostic never becomes the reader's sentence",
  },
  {
    script: "check-phone-scale.mjs",
    reads: "the phone shell — every type size is on her eight-rung ladder",
  },
  {
    script: "check-type-ladder.mjs",
    reads: "everything the phone gate does not — R23's ladder outside src/components/mobile",
  },
  {
    script: "check-icon-stroke.mjs",
    reads:
      "the TSX — a lucide shape may not take the painted 1.3 raw (it paints 0.87 on a 24 grid), and 1.4 is retired",
  },
  {
    script: "check-token-literals.mjs",
    reads: "the source against globals.css — no literal duplicates a token's value (R4)",
  },
  {
    script: "check-css-shadowed.mjs",
    reads: "globals.css against the TSX — no modifier is declared above the base it modifies",
  },
  {
    script: "check-floating-ground.mjs",
    reads: "the TSX — a floating surface stands on --c-bg-overlay, never on a card (R26)",
  },
  {
    script: "check-grond.mjs",
    reads: "the ground under the whole page — her passe-partout, her light, and the fixed curve",
  },
  {
    script: "check-off-palette.mjs",
    reads:
      "the TSX under src/components and src/app — a colour that equals no token in globals.css belongs to no theme (#737, row 76)",
  },
  {
    script: "check-paper-tokens.mjs",
    reads:
      "globals.css — the sheet carries the light palette in BOTH themes, and the line family one step darker (her P1 and P3)",
  },
  {
    script: "check-paper-min-size.mjs",
    reads:
      "the sheet's own components — nothing on paper is set below 10.5px, while 9px stays valid in the chrome (her §27.2)",
  },
  {
    script: "check-empty-sentences.mjs",
    reads: "nl.json — a waiting card says WHEN, not just that it is empty (her lege-kaarten table)",
  },
  {
    script: "check-signal-reason-first.mjs",
    reads: "the TSX — a lit tile hands its reason to the reading line, where it leads (R16)",
  },
  {
    script: "check-i18n-pairs.mjs",
    reads: "every locale — two keys that differ in English differ everywhere; no plural echoes",
  },
  {
    script: "check-i18n-placeholder-glue.mjs",
    reads: "every locale — a placeholder must keep the space in front of it (124 had eaten it)",
  },
  {
    script: "check-motion-ladder.mjs",
    reads: "the TSX — every duration named from her scale, and one easing curve (R10)",
  },
  {
    script: "check-radius-ladder.mjs",
    reads:
      "the builder's TSX — no surface on the rejected 12/8 radius ladder; tokens carry 14 / 9 / 3 (A2)",
  },
  {
    script: "check-vorm.mjs",
    reads: "the TSX — one shape token per resting card, on R17's token grammar",
  },
  {
    script: "check-specificity-tie.mjs",
    reads: "globals.css — no theme/state selector pair decided by source order alone",
  },
  {
    script: "check-local-dates.mjs",
    reads:
      "the TSX — a calendar date never comes through UTC (11 did), nor off the browser's calendar in a new place (#1834)",
  },
  {
    script: "check-dates-stay-dates.mjs",
    reads: "the TSX — a series handed to a chart carries dates AS DATES, not as text (8 did not)",
  },
  {
    script: "check-verboden.mjs",
    reads: "her toestanden.json the OTHER way — nothing we do that she forbids",
  },
  {
    script: "check-micro-label.mjs",
    reads:
      "the TSX and globals.css — a small uppercase label uses the one class, and that class still says 10.5/.09em/600 (R28)",
  },
  {
    script: "../harness/design/bronnen.mjs",
    reads: "her BRONNEN.md — how many live sources this harness has never opened",
  },
];

const results = [];
for (const gate of GATES) {
  const r = spawnSync(process.execPath, [resolve(HERE, gate.script)], {
    stdio: "inherit",
    encoding: "utf8",
  });
  // A gate that cannot even start (missing file, crash) is a FAILURE, never a pass —
  // silently skipping an unrunnable gate is how a checked thing becomes unchecked.
  const code = r.error ? 1 : (r.status ?? 1);
  if (r.error) {
    console.error(`[design-check] ${gate.script} could not run: ${r.error.message}`);
  }
  results.push({ ...gate, code });
}

/* A GATE WITH NOTHING TO READ ON THIS BOX EXITS 66 (#1592), the preflight's NOT RUN status
   (scripts/lib/stage_runner.sh). Two read her delivery, which no checkout carries and CI never
   will. Such a gate is listed as NOT RUN and never counted as passed — nor as failed, or no box
   but the one holding her files could run the other gates at all. */
const NOT_RUN = 66;
const failed = results.filter((r) => r.code !== 0 && r.code !== NOT_RUN);
const notRun = results.filter((r) => r.code === NOT_RUN);

console.log("");
console.log(
  `[design-check] ${results.length - failed.length - notRun.length}/${results.length} gate(s) passed` +
    (notRun.length ? `, ${notRun.length} NOT RUN (nothing to read on this box)` : ""),
);
for (const r of results) {
  const mark = r.code === 0 ? "PASS" : r.code === NOT_RUN ? "NOT RUN" : "FAIL";
  console.log(`  ${mark.padEnd(7)}  ${r.script.padEnd(26)} ${r.reads}`);
}

if (failed.length) {
  console.error(
    `\n[design-check] ${failed.length} gate(s) failed: ` +
      `${failed.map((f) => f.script).join(", ")}.\n` +
      `All gates ran — the list above is the COMPLETE set of findings, not the first one.`,
  );
  process.exit(1);
}
