#!/usr/bin/env node
/**
 * A PLACEHOLDER MAY NOT EAT THE WORD IN FRONT OF IT.
 *
 * The designer found three of these in Dutch by reading:
 *
 *   "Je grootste inkomsten{period}e was {value} van {entity}."   →  "…inkomstendeze maande was"
 *   "Je gemiddelde aankoop{period} is {value}."                   →  "…aankoopdeze maand is"
 *   "doel{value}"                                                 →  "doel€ 16.500"
 *
 * Swept mechanically, it was not three: **124 strings across twenty languages**. It is what a
 * machine translator does when it reads `{period}` as a word — the braces survive, the SPACE in
 * front of them does not, and the result is a sentence that reads as one long word. No screenshot
 * shows it, because it only appears once a value is interpolated.
 *
 * WHAT IS A DEFECT AND WHAT IS GRAMMAR. The rule has to survive Finnish, Estonian, Hungarian and
 * Latvian, where a case ending attaches to the value itself and `{value}in` is not a mistake but
 * the language working:
 *
 *   letters BEFORE the placeholder   → a lost space. Reported.
 *   letters on BOTH sides            → the placeholder is inside a word. Reported.
 *   letters AFTER it only            → a suffix. Allowed, in every locale.
 *
 * And whatever ENGLISH does is allowed everywhere: `{count}x` and `€{amount}` are shapes the
 * source chose, so a translation that keeps them is following it rather than breaking it.
 *
 * Run from `frontend/`:  node scripts/check-i18n-placeholder-glue.mjs
 */
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const DIR = "src/lib/i18n/messages";
const PLACEHOLDER = /\{(\w+)\}/g;

function flatten(node, prefix = "", out = new Map()) {
  for (const [key, value] of Object.entries(node)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === "object" && !Array.isArray(value)) flatten(value, path, out);
    else if (typeof value === "string") out.set(path, value);
  }
  return out;
}

/** The placeholders in `text` that have a letter in front of them (or on both sides). */
function glued(text) {
  const hits = [];
  PLACEHOLDER.lastIndex = 0;
  let m;
  while ((m = PLACEHOLDER.exec(text)) !== null) {
    const before = m.index > 0 ? text[m.index - 1] : "";
    if (/\p{L}/u.test(before)) hits.push(m[0]);
  }
  return hits;
}

const locales = readdirSync(DIR)
  .filter((f) => f.endsWith(".json"))
  .map((f) => f.slice(0, -5));
const english = flatten(JSON.parse(readFileSync(join(DIR, "en.json"), "utf8")));

const findings = [];
let checked = 0;

for (const locale of locales) {
  const strings = flatten(JSON.parse(readFileSync(join(DIR, `${locale}.json`), "utf8")));
  for (const [key, value] of strings) {
    checked++;
    const hits = glued(value);
    if (hits.length === 0) continue;
    // Whatever the source glues, a translation may glue too.
    const source = english.get(key) ?? english.get(key.replace(/_plural$/, ""));
    if (source && glued(source).length > 0) continue;
    findings.push({ locale, key, value, hits });
  }
}

if (findings.length === 0) {
  console.log(
    `[i18n-glue] ${checked} string(s) across ${locales.length} language(s): every placeholder keeps the space in front of it.`,
  );
  process.exit(0);
}

const byLocale = new Map();
for (const f of findings) byLocale.set(f.locale, (byLocale.get(f.locale) ?? 0) + 1);

console.error(
  `[i18n-glue] ${findings.length} string(s) where a placeholder has eaten the space in front of it:\n`,
);
for (const [locale, count] of [...byLocale].sort((a, b) => b[1] - a[1])) {
  console.error(`  ${locale} — ${count}`);
  for (const f of findings.filter((x) => x.locale === locale).slice(0, 3)) {
    console.error(`      ${f.key}`);
    console.error(`      ${JSON.stringify(f.value)}`);
  }
}
console.error(`
Fix: put the space back. \`"…inkomsten {period} was…"\`, not \`"…inkomsten{period}e was…"\`.

A machine translator reads {period} as a word and joins it to its neighbour; the braces come back
intact, so a check on the placeholder SET sees nothing wrong. Nothing renders differently until a
value is interpolated, which is why no screenshot has ever shown one of these.

A letter AFTER a placeholder is fine everywhere — that is a case ending in Finnish, Estonian,
Hungarian and Latvian, and this gate leaves it alone. Only the space in FRONT is enforced, and only
where English keeps one.`);
process.exit(1);
