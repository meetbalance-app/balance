#!/usr/bin/env node
/**
 * FIVE RUNGS, TWO CURVES — her motion scale, as a gate. `SPEC/beweging.md` v5.0.
 *
 * What this checked before: that a duration at a call site was NAMED rather than spelled. That
 * half still holds and is still the reason — `duration-[180ms]` is her card time today, and it is
 * also a literal with nothing behind it, which is exactly how the skeleton sweep drifted to 1.8s
 * against her 1400ms and stayed there for months.
 *
 * WHAT IT MISSED, and why the ladder shrank from thirteen to five. Naming a value proves it came
 * from somewhere; it does not prove there are not twelve somewheres. The tree carried 160 180 200
 * 220 260 300 420 460 520 560 620 760 for five kinds of movement — one decision and eleven
 * guesses, and a name on each of the eleven made them look decided. So this gate now also reads
 * the ladder OUT of `globals.css` and refuses a call site that names a rung which is not on it.
 * A rung that gets deleted takes its call sites down with it, loudly, in the same run.
 *
 * AND WHY NO `ease-*`. There are two curves and they divide by mass: geometry takes `--ease`
 * (`ease-vorm`), what leaves takes `--ease-weg` (`ease-weg`), and colour and opacity take plain
 * `ease`, which is the Tailwind DEFAULT and therefore needs no class at all. `ease-out`,
 * `ease-in` and `ease-in-out` are Tailwind's three, none of them hers, and each is a third opinion
 * about how this product decelerates.
 *
 * Scope is `.tsx` deliberately. The stylesheets spell the curves out longhand and carry loop
 * periods and dwell times that are not transitions at all; the drift lives in the utility classes.
 *
 * Run from `frontend/`:  node scripts/check-motion-ladder.mjs
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOT = "src";
const TOKENS = "src/app/globals.css";
const MIRROR = "src/lib/motion.ts";
/** `--t-vorm` -> 560. Filled by `ladder()`; only plain-ms rungs land here, not the `calc()` ones. */
const RUNG_MS = new Map();

/** Tailwind's own duration scale, and any bracketed number: both are values with no source. */
const LITERAL_DURATION = /\bduration-(?:\d+|\[\s*\d*\.?\d+\s*m?s\s*\])/g;
/** Tailwind's three curves. None of them is hers. */
const LITERAL_EASE = /\bease-(?:linear|in-out|in|out)\b/g;
/** A named rung at a call site: `duration-[var(--t-vorm)]`. The name is what gets checked. */
const NAMED_DURATION = /\bduration-\[var\((--t-[a-z-]+)\)\]/g;

/**
 * THE LADDER, READ RATHER THAN REMEMBERED.
 *
 * A hardcoded copy here would be a fourteenth place for a duration to live, and this gate exists
 * because the thirteenth was one too many. `globals.css` is the one place; a `--t-*` that is not
 * declared there cannot be named at a call site.
 */
function ladder() {
  const css = readFileSync(TOKENS, "utf8");
  const names = new Set();
  for (const m of css.matchAll(/^\s*(--t-[a-z-]+)\s*:\s*([^;]+);/gm)) {
    names.add(m[1]);
    const ms = /^(\d+)ms$/.exec(m[2].trim());
    if (ms) RUNG_MS.set(m[1], Number(ms[1]));
  }
  if (names.size === 0) {
    console.error(`[motion-ladder] no --t-* rungs found in ${TOKENS} — the gate cannot run.`);
    process.exit(1);
  }
  return names;
}

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) out.push(p);
  }
  return out;
}

/**
 * Blank out comments so prose ABOUT a duration cannot be reported as one — blanked, not removed:
 * a block comment deleted outright takes its newlines with it and every line number after it in
 * the file is then wrong, which is a finding you cannot follow to the place it names.
 */
function decomment(src) {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "))
    .replace(/^(\s*)\/\/.*$/gm, "$1");
}

/**
 * THE JS COPY, MIRRORED — the same shape `check-color-mirror.mjs` gives `src/lib/colors.ts`.
 *
 * framer-motion takes a JS number and CSS takes a token, so the five rungs have to exist twice.
 * A copy that is checked is a cache; a copy that is not is a second opinion, and a second opinion
 * about how long a card takes is exactly what this ladder was built to end.
 */
function mirror(rungValues) {
  const src = readFileSync(MIRROR, "utf8");
  const out = [];
  for (const [, name, secs] of src.matchAll(/^\s{2}(\w+):\s*([\d.]+),/gm)) {
    const css = rungValues.get(`--t-${name}`);
    if (css === undefined) {
      out.push({ where: `${MIRROR} T.${name}`, why: `--t-${name} is not declared in ${TOKENS}` });
      continue;
    }
    const ms = Math.round(Number(secs) * 1000);
    if (ms !== css) {
      out.push({ where: `${MIRROR} T.${name}`, why: `${ms}ms here, ${css}ms in ${TOKENS}` });
    }
  }
  return out;
}

const RUNGS = ladder();
const findings = [];
let onLadder = 0;

for (const d of mirror(RUNG_MS)) {
  findings.push({ file: d.where, line: 0, token: "mirror", why: d.why });
}

for (const file of walk(ROOT)) {
  const raw = readFileSync(file, "utf8");
  if (!/\b(?:duration-|ease-)/.test(raw)) continue;
  const lines = decomment(raw).split("\n");
  for (let i = 0; i < lines.length; i++) {
    for (const re of [LITERAL_DURATION, LITERAL_EASE]) {
      re.lastIndex = 0;
      let m;
      while ((m = re.exec(lines[i])) !== null) {
        findings.push({ file, line: i + 1, token: m[0], why: "spelled, not named" });
      }
    }
    NAMED_DURATION.lastIndex = 0;
    let m;
    while ((m = NAMED_DURATION.exec(lines[i])) !== null) {
      if (RUNGS.has(m[1])) onLadder += 1;
      else findings.push({ file, line: i + 1, token: m[0], why: `${m[1]} is not a rung` });
    }
  }
}

const rungs = [...RUNGS].sort().join(" · ");

if (findings.length === 0) {
  console.log(
    `[motion-ladder] ${onLadder} duration(s) at call sites, every one named from a rung that exists; no third easing curve.\n` +
      `               rungs in ${TOKENS}: ${rungs}`,
  );
  process.exit(0);
}

console.error(`[motion-ladder] ${findings.length} motion value(s) off her ladder:\n`);
for (const f of findings) console.error(`  - ${f.file}:${f.line}  ${f.token}   (${f.why})`);
console.error(`
Fix: name the value from a rung that exists, or delete it.

  duration-150             ->  nothing at all         the DEFAULT is --t-vinger, 180ms
  duration-[200ms]         ->  duration-[var(--t-vlak)]   content arriving or leaving   300ms
  duration-[var(--t-kaart)]->  duration-[var(--t-vinger)] the old thirteen are gone
  ease-out                 ->  delete it              colour and opacity take plain \`ease\`
  a geometry transition    ->  ease-vorm              height, width, radius, position

The five rungs, from ${TOKENS}:
  --t-tik     110ms  ease-out-ish  a press, a tick, a toggle
  --t-vinger  180ms  ease          hover, chevron, the ⋯ appearing        <- the Tailwind DEFAULT
  --t-vlak    300ms  ease          opacity, blur, a menu, a tooltip
  --t-vorm    560ms  --ease        height, width, radius, position, Zen, drawers
  --t-kamer   760ms  --ease        the page ground, the theme, the orb's level
plus --t-*-weg (x 0,6, because leaving is faster than arriving) and --t-detail/--d-kamer, the
200ms she states three times and her own five-duration table does not carry.

Declared and available right now: ${rungs}

A transition with NO duration is fine and usually better: tailwind.config.js points the defaults
at --t-vinger and plain \`ease\`. A loop period or a dwell time is not a duration at all — those
live beside \`shimmer\` in the config's \`animation\` block, or as --loop-* / --dwell-* in the CSS.`);
process.exit(1);
