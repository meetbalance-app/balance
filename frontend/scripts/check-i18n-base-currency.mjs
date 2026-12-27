#!/usr/bin/env node
/**
 * AN ENGLISH TEXT THAT DOES NOT NAME THE EURO MAY NOT HAVE A TRANSLATION THAT DOES (#1928).
 *
 * Since #1850 an amount is in the installation's base currency, and 25 English texts that said
 * "euro", "EUR" or "€" say "the base currency" now, or name no currency at all. The English moved
 * and the snapshot was re-taken as if the change were cosmetic, so the twenty machine-filled
 * languages and the hand-written Dutch kept the euro: a dollar installation read "converted to
 * euros" under a dollar total, and "Value (EUR)" over a column of dollars. `i18n:check` measures key
 * parity and scripts, `check_en_source_moved.py` measures whether the English moved since the last
 * reconciliation; neither reads what a translation SAYS, and the reconciliation had been taken.
 *
 * WHAT IT READS: per key, whether the English names the euro (€, EUR, the word), and if it does not,
 * whether a translation does, by the sign, the code or the language's own word for it (`EURO_WORDS`).
 * A word for Europe begins like one for the euro in most of these languages and is not the
 * currency (`NOT_THE_EURO`).
 *
 * WHAT IT CANNOT SEE: a translation that names another fixed currency, and a euro written in a form
 * this list does not know. A language added to the app reads with the English word until it is
 * listed here.
 *
 * THE REFILL. `--null` nulls every value it names in the machine-filled languages, which is how a
 * changed key is refilled (docs/rules/frontend.md): `npm run i18n:translate` fills what is null.
 * Dutch is written by hand and is never nulled; its findings are printed to be rewritten.
 *
 * Run from `frontend/`:
 *   node scripts/check-i18n-base-currency.mjs              # the gate (part of `npm run i18n:check`)
 *   node scripts/check-i18n-base-currency.mjs --null       # prepare the refill
 *   node scripts/check-i18n-base-currency.mjs --dir=<dir>  # read another messages directory
 */
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const MESSAGES = join(HERE, "..", "src", "lib", "i18n", "messages");
const SOURCE_LOCALE = "en";
/** As in `i18n-translate.mjs`: written by a person, so never nulled for a machine to refill. */
const HAND_MAINTAINED = new Set(["nl"]);

/**
 * The word for the euro in each language, as the start of a word: an inflected form starts with
 * it (Polish `eurach`, Czech `eurech`, Lithuanian `eurais`, Hungarian `euróban`, Slovene `evrih`),
 * and so does a compound (`eurokoers`, `Eurokurs`, `euróárfolyam`). English keeps the whole word,
 * because a text read as naming the euro is a text this gate skips.
 */
const EURO_WORDS = {
  bg: ["евро"],
  cs: ["eur"],
  da: ["eur"],
  de: ["eur"],
  el: ["ευρώ", "ευρω"],
  en: ["euro"],
  es: ["eur"],
  et: ["eur"],
  fi: ["eur"],
  fr: ["eur"],
  hu: ["eur"],
  it: ["eur"],
  lt: ["eur"],
  lv: ["eiro", "eur"],
  nb: ["eur"],
  nl: ["eur"],
  pl: ["eur"],
  pt: ["eur"],
  ro: ["eur"],
  sk: ["eur"],
  sl: ["evr", "eur"],
  sv: ["eur"],
};

/** Words that begin like a word for the euro and are not the currency: Europe in each language
 *  (`Europa`, `Eurooppa`, `Evropa`, `Eiropa`, `Европа`, `Ευρώπη`), and Greek `ευρωστία`, robustness. */
const NOT_THE_EURO = [
  "europ",
  "euroop",
  "európ",
  "evrop",
  "eirop",
  "европ",
  "ευρώπ",
  "ευρωπ",
  "ευρωστ",
];

const WORD = /[\p{L}\p{M}]+/gu;
const CODE = /(?<![A-Za-z])EUR(?![A-Za-z])/;

/** Whether `text`, in `locale`, names the euro: its sign, its code, or the language's word for it. */
export function namesTheEuro(text, locale) {
  const normal = String(text).normalize("NFC");
  if (normal.includes("€") || CODE.test(normal)) return true;
  const stems = EURO_WORDS[locale] ?? EURO_WORDS[SOURCE_LOCALE];
  for (const [word] of normal.matchAll(WORD)) {
    const lower = word.toLowerCase();
    if (NOT_THE_EURO.some((not) => lower.startsWith(not))) continue;
    if (stems.some((stem) => lower.startsWith(stem))) return true;
  }
  return false;
}

/** Every string leaf, `a.b.c` -> value; a list is not a sentence and is left out. */
function flatten(node, prefix = "", out = new Map()) {
  for (const [key, value] of Object.entries(node)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === "object" && !Array.isArray(value)) flatten(value, path, out);
    else if (typeof value === "string") out.set(path, value);
  }
  return out;
}

/** `{locale, key, text}` for each translation that names the euro where the English does not. */
export function findingsOver(source, translations) {
  const out = [];
  const flat = Object.entries(translations).map(([locale, messages]) => [
    locale,
    flatten(messages),
  ]);
  for (const [key, english] of flatten(source)) {
    if (namesTheEuro(english, SOURCE_LOCALE)) continue;
    for (const [locale, strings] of flat) {
      const text = strings.get(key);
      if (text !== undefined && namesTheEuro(text, locale)) out.push({ locale, key, text });
    }
  }
  return out;
}

function setNull(messages, key) {
  const parts = key.split(".");
  let node = messages;
  for (const part of parts.slice(0, -1)) node = node[part];
  node[parts[parts.length - 1]] = null;
}

/** The CLI, returning its exit code; `print` and `complain` are the two streams. */
export function run(argv, print = console.log, complain = console.error) {
  const dirArg = argv.find((a) => a.startsWith("--dir="));
  const dir = dirArg ? dirArg.slice("--dir=".length) : MESSAGES;
  const read = (locale) => JSON.parse(readFileSync(join(dir, `${locale}.json`), "utf8"));
  const locales = readdirSync(dir)
    .filter((f) => /^[a-z]{2}\.json$/.test(f))
    .map((f) => f.slice(0, -5))
    .filter((l) => l !== SOURCE_LOCALE)
    .sort();
  const translations = Object.fromEntries(locales.map((l) => [l, read(l)]));
  const findings = findingsOver(read(SOURCE_LOCALE), translations);

  if (argv.includes("--null")) {
    const byHand = findings.filter((f) => HAND_MAINTAINED.has(f.locale));
    const touched = new Set();
    for (const f of findings) {
      if (HAND_MAINTAINED.has(f.locale)) continue;
      setNull(translations[f.locale], f.key);
      touched.add(f.locale);
    }
    for (const locale of touched) {
      writeFileSync(
        join(dir, `${locale}.json`),
        JSON.stringify(translations[locale], null, 2) + "\n",
      );
    }
    print(
      `[i18n-base-currency] nulled ${findings.length - byHand.length} value(s) in ` +
        `${touched.size} language(s); refill them with \`npm run i18n:translate -- --locales=<xx>\`.`,
    );
    for (const f of byHand) print(`  ${f.locale} by hand: ${f.key}  ${JSON.stringify(f.text)}`);
    return 0;
  }

  if (findings.length === 0) {
    print(
      `[i18n-base-currency] no translation in ${locales.length} language(s) names the euro where ` +
        "the English does not.",
    );
    return 0;
  }
  const byKey = new Map();
  for (const f of findings) byKey.set(f.key, [...(byKey.get(f.key) ?? []), f.locale]);
  complain(
    `[i18n-base-currency] FAILED — ${byKey.size} key(s), ${findings.length} translation(s) name ` +
      "the euro where the English does not:",
  );
  for (const [key, where] of byKey) complain(`  ${key}  (${where.length}: ${where.join(" ")})`);
  complain(
    "\n    Machine-filled languages: `node scripts/check-i18n-base-currency.mjs --null`, then " +
      "`npm run i18n:translate -- --locales=<xx>` per language (docs/rules/frontend.md, i18n).\n" +
      "    Dutch (nl): rewrite the value by hand, as the English says it.",
  );
  return 1;
}

if (process.argv[1] && /check-i18n-base-currency\.mjs$/.test(process.argv[1])) {
  process.exit(run(process.argv.slice(2)));
}
