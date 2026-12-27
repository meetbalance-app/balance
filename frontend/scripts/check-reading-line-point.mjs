#!/usr/bin/env node
/**
 * THE READING LINE'S POINT SURVIVES THE CUT — her ruling of 10 August, as a gate.
 *
 * A reading line built from clauses is trimmed by `fitReadingLine`, which drops clauses from the
 * BACK and never drops the first. That is the right direction, and it has one failure mode that
 * is invisible in every screenshot: if the clause carrying the FIGURE sits at the back, a narrow
 * column sheds it and what remains still reads as a finished sentence.
 *
 * Measured on the running board, three column widths, ten clause lists: nine were fine and one
 * was not. *"Trends per categorie"* printed "Verbouwing groeide in 2026 hardst" at every width and
 * shed "van € 240 naar € 320 per maand" at every width — the claim survived, the measure did not.
 * There is no ellipsis and no gap to notice; the sentence is shorter and says something else.
 * *Spaardoelen* is the useful contrast: it sheds a clause too, and keeps its figure, so shedding
 * is not the defect — WHERE the figure sits is.
 *
 * So the rule is checkable without rendering anything at any width: in a clause list, if any
 * clause carries a figure, THE FIRST ONE MUST. Then the shortest form the line can ever collapse
 * to still carries its measure, and a card that is trimmed says less rather than something else.
 *
 * She ranked the repairs in this order, and the gate only enforces the last of them:
 *   1. give the line two lines of budget (`noteLines={2}`), as Terugkerend has;
 *   2. if the figure still does not fit, render nothing — "better no sentence than one that has
 *      lost its point";
 *   3. and in all cases, put the figure-bearing clause first.
 *
 * WHAT COUNTS AS A FIGURE. An interpolated amount, percentage or count — a formatter call
 * (`formatEur`, `formatMoney`, `formatPercent`, `formatWholeCurrency`, `formatMetric`) or a
 * `count:` / `pct:` binding. A bare year is NOT a figure: "{year}" is a period label, it is what
 * the clause is ABOUT rather than what it measures, and treating it as one would have passed the
 * exact card this gate exists for.
 *
 * AND WHAT AN ANCHOR IS. Read absolutely, "the figure goes first" collides with R18, which puts
 * the ANCHOR first — "stand van vandaag", "per maand over 12 maanden", "vandaag". Three of the
 * four lists on this board open that way, and all three keep their figure at every column width
 * measured, because an anchor is short and makes no claim: trimmed to it alone, the line says
 * less and nothing else.
 *
 * The card that failed is the one whose first clause NAMES A SUBJECT and says what it did —
 * "Verbouwing groeide in 2026 hardst". That is a claim, and a claim whose measure sits behind it
 * survives a cut as an assertion without its evidence. So the gate reports a first clause that
 * interpolates a subject (`name:` / `label:` / `category:`) and carries no figure while a later
 * clause does. An anchor is not a subject, and is left where R18 puts it.
 *
 * Run from `frontend/`:  node scripts/check-reading-line-point.mjs
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOT = "src";

/** A clause carries a figure when it interpolates a formatted amount or a counted quantity. */
const FIGURE =
  /\b(?:formatEur|formatMoney|formatWholeCurrency|formatMetric|formatPercent|formatDecimal)\s*\(|\b(?:count|pct|percent|amount|total|value|diff|delta|from|to|low|high|target)\s*:/;

/** `{year}`-only bindings: a period label, not a measure. Kept out of FIGURE deliberately. */
const YEAR_ONLY = /^\s*year\s*:/;

/** A clause that names a THING is making a claim about it; an anchor names a moment. */
const SUBJECT = /\b(?:name|label|category|merchant|counterparty)\s*:/;

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) out.push(p);
  }
  return out;
}

/**
 * Split a `note={[ … ]}` body into its top-level clauses.
 *
 * Depth-counted rather than split on commas: every clause in this codebase is a ternary around a
 * `t(...)` call with an object argument, so a comma split would cut inside the arguments and
 * report the halves as clauses of their own.
 */
function clausesOf(body) {
  const out = [];
  let depth = 0;
  let current = "";
  for (const ch of body) {
    if ("([{".includes(ch)) depth++;
    else if (")]}".includes(ch)) depth--;
    if (ch === "," && depth === 0) {
      out.push(current);
      current = "";
      continue;
    }
    current += ch;
  }
  if (current.trim()) out.push(current);
  return out.map((c) => c.trim()).filter(Boolean);
}

/** Strip comments so a comment MENTIONING a formatter cannot make a clause look like a figure. */
function decomment(src) {
  return src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

const findings = [];
let lists = 0;

for (const file of walk(ROOT)) {
  const raw = readFileSync(file, "utf8");
  if (!raw.includes("note={[")) continue;
  const lines = raw.split("\n");

  for (let i = 0; i < lines.length; i++) {
    if (!lines[i].includes("note={[")) continue;
    // Take the bracketed body by counting depth from the `[`.
    const startIdx = raw.indexOf("note={[", lines.slice(0, i).join("\n").length);
    let depth = 0;
    let end = -1;
    for (let k = raw.indexOf("[", startIdx); k < raw.length; k++) {
      if (raw[k] === "[") depth++;
      else if (raw[k] === "]") {
        depth--;
        if (depth === 0) {
          end = k;
          break;
        }
      }
    }
    if (end === -1) continue;
    const body = decomment(raw.slice(raw.indexOf("[", startIdx) + 1, end));
    const clauses = clausesOf(body);
    if (clauses.length < 2) continue;
    lists++;

    const carries = clauses.map((c) => FIGURE.test(c) && !YEAR_ONLY.test(c));
    if (!carries.some(Boolean)) continue; // no figure anywhere: nothing to lose
    if (carries[0]) continue; // the point is already in the clause that is never dropped
    if (!SUBJECT.test(clauses[0])) continue; // an anchor, not a claim — R18 puts it first

    const firstFigure = carries.findIndex(Boolean);
    findings.push({
      file,
      line: i + 1,
      firstFigure: firstFigure + 1,
      clause: clauses[firstFigure].replace(/\s+/g, " ").slice(0, 80),
    });
  }
}

if (findings.length === 0) {
  console.log(
    `[reading-line-point] ${lists} clause list(s): every one keeps its figure in the clause that is never dropped.`,
  );
  process.exit(0);
}

console.error(
  `[reading-line-point] ${findings.length} reading line(s) can be trimmed to a claim without its measure:\n`,
);
for (const f of findings) {
  console.error(`  - ${f.file}:${f.line}`);
  console.error(`      clause ${f.firstFigure} carries the figure, clause 1 does not:`);
  console.error(`      ${f.clause}`);
}
console.error(`
Fix: move the clause carrying the figure to the FRONT of the list. Clauses are shed from the back
and the first is never dropped, so a figure at the back disappears in a narrow column and leaves a
sentence that still reads complete — the claim without its measure. If the two read badly in that
order, rewrite them so the first clause says what happened AND by how much, and let the qualifier
(a ranking, a period, a share) be the part that may go.`);
process.exit(1);
