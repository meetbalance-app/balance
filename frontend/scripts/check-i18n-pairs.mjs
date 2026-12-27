#!/usr/bin/env node
/**
 * TWO KEYS THAT DIFFER IN THE SOURCE MUST DIFFER IN EVERY LANGUAGE — her gate, 12 August.
 *
 * It knows nothing about meaning and does not need to. When a distinction is carried by WORDS
 * rather than by formatting — and it has to be, because formatting does not survive the reading
 * line's trim and colour never carries a statement alone — that distinction is unguarded in
 * twenty-one languages the moment it leaves English.
 *
 * It happened on the first pair we built. `income.answerConcentration` says where the money came
 * FROM; `income.answerConcentrationRisk` says what happens if that source stops, and it is the one
 * a warning tile points at. French came back "provient d'une seule source" and Swedish "kommer
 * från en källa" — both of them the FIRST sentence again, in the key whose whole reason for
 * existing is not to be it. A translator handed one string at a time cannot see that the other
 * exists. The completeness check was green (both keys present) and the placeholder gate was green
 * (`{pct}` intact): neither can see a sentence that says the wrong thing, but both would have seen
 * that the two sentences were the same.
 *
 * THREE CHECKS, all string comparison:
 *
 *   1. A declared PAIR differs in every locale, because it differs in English. Hand-maintained,
 *      because only a person knows which two keys are a pair — there are few and they are named
 *      below.
 *   2. No `X_plural` echoes `X` in EVERY language. Two weaker readings misfire: across all
 *      twenty-two it fires 237 times (Czech using one form where English uses two is Czech, not a
 *      defect), and in English alone it fires six (English does not inflect "{count} shown", but
 *      Polish does, so the key earns its keep elsewhere). A plural identical everywhere is used by
 *      nobody.
 *   3. A CLAUSE never ends in a full stop. Reading lines are joined with " · ", so a period stops
 *      the sentence at the one place it is supposed to continue. Seven of twenty came back with
 *      one on the pair above.
 *
 * WHAT IT CANNOT DO, said plainly: catch a translation that differs and still says the wrong
 * thing. That stays human. Asking for the pair TOGETHER, with the distinction named, got all
 * twenty right on the second attempt — the question was the problem, not the machine.
 *
 * Run from `frontend/`:  node scripts/check-i18n-pairs.mjs
 */
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const DIR = "src/lib/i18n/messages";

/**
 * Pairs whose whole point is that they are not each other. Add one whenever a distinction is put
 * into words: the entry costs a line and it is the only thing standing between the distinction and
 * a translator who cannot see both halves.
 */
const PAIRS = [
  {
    a: "income.answerConcentrationRisk",
    b: "income.answerConcentration",
    why: "the signalling clause says what happens if the source stops; the plain one says where the money came from",
  },
  {
    a: "budgets.target.weeklyRefill",
    b: "budgets.target.weekly",
    why: "a weekly top-up fills the envelope UP TO X a week; a weekly target sets X aside every week",
  },
];

/** Reading-line clauses, by the naming this codebase already uses. Joined with " · ". */
const CLAUSE = /(^|\.)(answer[A-Z]\w*|signalReason)$/;

function flatten(node, prefix = "", out = new Map()) {
  for (const [key, value] of Object.entries(node)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === "object" && !Array.isArray(value)) flatten(value, path, out);
    else if (typeof value === "string") out.set(path, value);
  }
  return out;
}

const locales = readdirSync(DIR)
  .filter((f) => f.endsWith(".json"))
  .map((f) => f.slice(0, -5));
const strings = new Map(
  locales.map((l) => [l, flatten(JSON.parse(readFileSync(join(DIR, `${l}.json`), "utf8")))]),
);
const en = strings.get("en");

const findings = [];

// 1 — a declared pair differs everywhere.
for (const pair of PAIRS) {
  if (!en.has(pair.a) || !en.has(pair.b)) {
    findings.push({ kind: "pair-missing", pair, locale: "en" });
    continue;
  }
  if (en.get(pair.a) === en.get(pair.b)) {
    findings.push({ kind: "pair-same-source", pair, locale: "en" });
    continue;
  }
  for (const [locale, table] of strings) {
    const a = table.get(pair.a);
    const b = table.get(pair.b);
    if (a === undefined || b === undefined) continue; // the completeness check owns that
    if (a === b) findings.push({ kind: "pair-flattened", pair, locale, text: a });
  }
}

/* 2 — a plural that no language needs.
   Two weaker versions were tried and both misfire. Across all twenty-two it reported 237, nearly
   every one a language using one form where English uses two — a question about Czech, not about
   us. In English alone it reported six, and those are not defects either: English does not inflect
   "{count} shown", but Czech and Polish do, so the key earns its keep in the languages that need
   it. What IS one key too many is a plural that echoes its singular in EVERY language: then no
   language is using it, and the resolver's whole mechanism runs to arrive back where it started. */
for (const [key, value] of en) {
  if (!key.endsWith("_plural")) continue;
  const baseKey = key.slice(0, -7);
  if (en.get(baseKey) !== value) continue;
  const everywhere = [...strings.values()].every((table) => {
    const a = table.get(key);
    const b = table.get(baseKey);
    return a === undefined || b === undefined || a === b;
  });
  if (everywhere)
    findings.push({ kind: "plural-identical", key, locale: "every language", text: value });
}

// 3 — a clause does not end a sentence it is in the middle of.
for (const [locale, table] of strings) {
  for (const [key, value] of table) {
    if (!CLAUSE.test(key)) continue;
    if (/[.。]$/.test(value.trim()))
      findings.push({ kind: "clause-period", key, locale, text: value });
  }
}

if (findings.length === 0) {
  console.log(
    `[i18n-pairs] ${PAIRS.length} declared pair(s) distinct in all ${locales.length} language(s); no plural echoes its singular; no clause ends in a full stop.`,
  );
  process.exit(0);
}

console.error(`[i18n-pairs] ${findings.length} finding(s):\n`);
for (const f of findings) {
  if (f.kind === "pair-flattened") {
    console.error(`  ${f.locale}: ${f.pair.a} and ${f.pair.b} are the SAME sentence`);
    console.error(`      ${JSON.stringify(f.text)}`);
    console.error(`      they differ in English — ${f.pair.why}`);
  }
  if (f.kind === "pair-same-source")
    console.error(
      `  en: ${f.pair.a} and ${f.pair.b} are identical — then one of them is one too many`,
    );
  if (f.kind === "pair-missing")
    console.error(`  en: ${f.pair.a} / ${f.pair.b} — a declared pair is missing`);
  if (f.kind === "plural-identical") {
    console.error(`  ${f.locale}: ${f.key} says exactly what its singular says`);
    console.error(`      ${JSON.stringify(f.text)}`);
  }
  if (f.kind === "clause-period") {
    console.error(`  ${f.locale}: ${f.key} ends in a full stop, inside a line joined with " · "`);
    console.error(`      ${JSON.stringify(f.text)}`);
  }
}
console.error(`
Fix, per kind:

  the same sentence twice   ask for the PAIR, naming the distinction — "these two must be tellable
                            apart with the colour removed". One string at a time cannot work: the
                            translator does not know the other exists.
  a plural that echoes      write the plural, or delete it and let the singular stand.
  a full stop in a clause   drop it. The reading line continues with " · " and a period stops it.

This gate reads strings and nothing else. A translation that DIFFERS and still says the wrong thing
is invisible to it, and stays a person's job.`);
process.exit(1);
