#!/usr/bin/env node
/**
 * check-dates-stay-dates — a series handed to a chart carries dates AS DATES.
 *
 * HER RULING OF 14 AUGUST, and she asked for the sharper form deliberately. The obvious gate
 * checks the AXIS: an `XAxis` keyed on a text field. That catches what was there and misses what
 * comes next, because the mistake happens a step earlier — a date is turned into text, and from
 * that moment nothing can put it back on time. "Zodra je een datum tot tekst maakt, is hij geen
 * datum meer." So this fires at the flattening, wherever the axis later points.
 *
 * WHY IT MATTERED. On a category axis points are spaced by array index, so seventy-six days with
 * a five-day hole are drawn exactly as wide as seventy-one consecutive ones. That does not merely
 * hide a gap: it makes every distance between two readings equal, and on a net-worth line the
 * time between two points is half of what you are reading — € 400 in one day looked identical to
 * € 400 over a week.
 *
 * EIGHT SURFACES DID IT and none of them knew about the others: Vermogen's drawer, the net-worth
 * report tab, Inkomsten versus uitgaven, the hero sparkline, both hand-built phone SVGs, and the
 * cashflow and overview report tabs. Three of the eight were found only because this gate was
 * written — they keyed on `name` rather than on a label, so an axis-shaped check would have
 * needed luck.
 *
 * WHAT IT READS. Inside a chart-series builder — a `useMemo`/`const` whose value is handed to a
 * recharts container as `data=` — an object literal that calls a date-to-text formatter
 * (`monthLabel`, `seriesMonthLabel`, `formatMonthLabel`, `formatDate`, `toLocaleDateString`) and
 * does NOT also carry a `ts:` field. Carrying a label is fine; carrying ONLY a label is not,
 * because then the axis has nothing temporal to be keyed on.
 *
 * ONE ESCAPE, annotated on the builder: `dates-stay-dates:not-a-timeline`. `monthLabel` also
 * takes a bare month NUMBER — 1 to 12 inside one known year — which is not a point on a
 * timeline. A series that is twelve entries by construction has no gap to draw and no distance
 * to get wrong. The check cannot read a type, so that case says so in words.
 *
 * The one way to get a `ts` is `withTimeGaps` in `lib/utils.ts`, which also inserts the missing
 * days so the line breaks over them. That makes the helper the choke point rather than this
 * check: the same shape as `--cp-x` and the motion tokens, one value flowing instead of two
 * things kept in step. This gate exists for the case where somebody builds the series by hand.
 *
 * WHAT IT CANNOT SEE, stated so a green run is not mistaken for a proof: a series flattened in a
 * DIFFERENT file and imported, a formatter reached through a variable, and a hand-built SVG that
 * never touches recharts at all (two exist, on the phone; both place points by timestamp and
 * neither can be checked here). It also says nothing about series that are not dated — a
 * category axis over category names is exactly right.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ROOT = "src";

/** Turning a date into text. `monthLabel` also takes a bare month NUMBER, which is not a date. */
const FLATTENERS = /\b(seriesMonthLabel|formatMonthLabel|formatDate|toLocaleDateString)\s*\(/;
/** `monthLabel(m.month)` where the month is a "YYYY-MM" string — a number-keyed one is a count. */
const MONTH_LABEL = /\bmonthLabel\s*\(\s*[A-Za-z_$][\w$]*\.(month|date)\b/;

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === "node_modules" || entry === ".next") continue;
      walk(full, out);
    } else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
}

/** The identifiers this file hands to a recharts container as `data=`. */
function chartSeriesNames(source) {
  const names = new Set();
  for (const m of source.matchAll(/\bdata=\{([A-Za-z_$][\w$.]*)\}/g)) {
    names.add(m[1].split(".")[0]);
  }
  return names;
}

/**
 * The body of `const <name> = ...` up to the next top-level `const`/`function`, which is enough
 * to hold a `useMemo` builder and small enough not to swallow the component around it.
 */
function builderStart(source, name) {
  const at = source.search(new RegExp(`\\bconst\\s+${name}\\b`));
  return at < 0 ? null : at;
}

/** The declaration itself, up to the next top-level `const`/`function` — enough for a `useMemo`. */
function builderBody(source, at) {
  const after = source.slice(at + 1);
  const end = after.search(/\n\s{0,2}(const|function|export|return)\s/);
  return after.slice(0, end < 0 ? 4000 : end);
}

/** The few lines directly above it, which is where a reader writes a note about it. */
function annotationAbove(source, at) {
  return source.slice(Math.max(0, at - 500), at);
}

const findings = [];
let builders = 0;

for (const file of walk(ROOT)) {
  const source = readFileSync(file, "utf8");
  if (!/recharts/.test(source)) continue;
  for (const name of chartSeriesNames(source)) {
    const at = builderStart(source, name);
    if (at === null) continue; // imported, or a prop — outside what one file can see
    const body = builderBody(source, at);
    builders += 1;
    const flattens = FLATTENERS.test(body) || MONTH_LABEL.test(body);
    // A DOCUMENTED EXCEPTION, and it has to be documented because the check cannot see a type.
    // `monthLabel` also takes a bare month NUMBER — 1 to 12 inside one known year — and that is
    // not a point on a timeline. Where a series is twelve entries by construction there is no
    // gap to draw and no distance to get wrong, so the annotation names that rather than the
    // check guessing it.
    const excused = /dates-stay-dates:not-a-timeline/.test(annotationAbove(source, at) + body);
    if (flattens && !excused && !/\bts\b\s*[:,]/.test(body) && !/withTimeGaps\s*\(/.test(body)) {
      const line = source.slice(0, at).split("\n").length;
      findings.push({ file: relative(".", file), line, name });
    }
  }
}

if (findings.length) {
  console.error(`[dates-stay-dates] ${findings.length} chart series turn a date into text:`);
  for (const f of findings) console.error(`  - ${f.file}:${f.line}  series \`${f.name}\``);
  console.error(
    '\nFix: keep the date IN the series and format at the tick. `withTimeGaps(rows, "day"|"month")`\n' +
      "from lib/utils gives every row a `ts`, puts the unmeasured days back on the axis without a\n" +
      "value, and lets the line break over them; the axis then takes\n" +
      '  type="number" scale="time" domain={["dataMin", "dataMax"]}\n' +
      "and a `tickFormatter` does the wording. A label alongside `ts` is fine — a label INSTEAD of\n" +
      "it is what leaves the axis nothing temporal to stand on.",
  );
  process.exit(1);
}

console.log(`[dates-stay-dates] ${builders} chart series; none turns a date into text`);
console.log(
  "  NOT CHECKED, so a green run is not read as more than it is: a series flattened in another\n" +
    "  file and imported, a formatter reached through a variable, and the two hand-built SVGs that\n" +
    "  never touch recharts — those place their points by timestamp and are covered by review, not\n" +
    "  by this. Undated series are out of scope: a category axis over category names is correct.",
);
