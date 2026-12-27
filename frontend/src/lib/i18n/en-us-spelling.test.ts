/**
 * The app's English is American English, for every English reader (#1822).
 *
 * The owner's decision of 30 September 2026: `en` is `en-US` for everyone — American spelling
 * (*categorized*, *behavior*, *color*, *canceled*) and American words (*checking* for a current
 * account, *cash flow* in two words, *two weeks* for a fortnight). The notation — date, number,
 * currency, first weekday — follows the installation's country (#1799) and is not judged here.
 *
 * WHAT IT READS: the English source (`en.json`, every value) and the English help (`docs/help/*.md`,
 * not the translated folders, plus the label sets of the help's drawings and the help's own
 * chrome). WHAT IT REFUSES: the British forms in `BRITISH` below, *tick* in any form (a box gets
 * a *checkmark*), *cashflow* as one word, and *current account*; and in the English help, a euro
 * amount or the word *euro*.
 *
 * IDENTIFIERS AND NAMES ARE NOT PROSE. A code span, a link target, a heading anchor, a figure id,
 * a `{placeholder}` and a dotted or underscored token (`cashflow_by_category`, `cashflow.v1`) are
 * taken out before the words are read — those are names the code answers to, and renaming one
 * breaks a link or an API rather than fixing a spelling. `PROPER_NAMES` takes out the few names
 * that are spelled their own way; each carries its reason.
 *
 * WHAT IT CANNOT SEE: a British word not on the list, a British turn of phrase, and English that
 * the backend writes at run time. The list is the forms this app actually used when it was
 * converted, plus their obvious family.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import en from "./messages/en.json";

const REPO = join(process.cwd(), "..");
const HELP_DIR = join(REPO, "docs", "help");
const FIGURES_DIR = join(process.cwd(), "src", "components", "help", "figures");
const HELP_UI = join(process.cwd(), "src", "components", "help", "help-ui.ts");

/** A British form, and what American English writes instead. */
const BRITISH: { form: RegExp; american: string }[] = [
  {
    form: /\b(?:un|re|pre|auto-)?(?:categor|recogn|author|synchron|personal|custom|visual|real|organ|priorit|summar|normal|final|minim|maxim|optim|anonym|pseudonym|amort|apolog|emphas|util|standard|initial|special|capital|local|item|critic|memor|stabil|sanit|random|monet|central|rational)is(?:e|ed|es|ing|ation|ations|able|er|ers)\b/gi,
    american: "-ize / -ization (categorize, recognize, authorize, …)",
  },
  { form: /\banalys(?:e|ed|ing)\b/gi, american: "analyze" },
  {
    form: /\b(?:colour|behaviour|favour|honour|neighbour|labour|humour|rumour|flavour|harbour|endeavour|vigour|rigour|odour|armour)\w*/gi,
    american: "-or (color, behavior, favor, …)",
  },
  { form: /\b(?:centre|metre|litre|fibre|theatre)[sd]?\b/gi, american: "-er (center, …)" },
  {
    form: /\b(?:cancel|label|model|travel|level|fuel|total|signal|channel|dial|equal|marvel)l(?:ed|ing|er|ers)\b/gi,
    american: "one l (canceled, labeled, modeled, …)",
  },
  {
    form: /\b(?:enrol|enrols|enrolment|enrolments|fulfil|fulfils|fulfilment|instalments?)\b/gi,
    american: "enroll, fulfill, installment",
  },
  { form: /\b(?:licences?|defence|offence|pretence)\b/gi, american: "license, defense, offense" },
  {
    form: /\b(?:catalogues?|catalogued|dialogues?|analogue)\b/gi,
    american: "catalog, dialog, analog",
  },
  { form: /\bgrey(?:s|ed|ing)?\b/gi, american: "gray" },
  {
    form: /\b(?:judgements?|acknowledgements?|ageing|programmes?)\b/gi,
    american: "judgment, acknowledgment, aging, program",
  },
  {
    form: /\b(?:whilst|amongst|learnt|spelt|maths|per cent|dearer|nought)\b/gi,
    american: "while, among, learned, spelled, math, percent, more expensive, zero",
  },
  {
    form: /\b(?:year|month|week)-on-(?:year|month|week)\b/gi,
    american: "year-over-year, month-over-month",
  },
  /* Not even as a verb (the designer, 1 October 2026, #1888): one English version since #1841, and
     its box gets a checkmark. */
  {
    form: /\b(?:un)?tick(?:s|ed|ing)?\b/gi,
    american: "checkmark; checked / unchecked or select (a checkbox)",
  },
  { form: /\bfortnight(?:ly|s)?\b/gi, american: "two weeks" },
  { form: /\bcashflows?\b/gi, american: "cash flow, in two words" },
  { form: /\bcurrent accounts?\b/gi, american: "checking account" },
];

/**
 * Names spelled their own way, taken out before the words are read. Each is a name, never a
 * sentence: a sentence that needs an exception is a sentence to rewrite.
 */
const PROPER_NAMES: { name: string; why: string }[] = [];

/**
 * Where "euro" names the ECB's own quote currency, not the reader's. The ECB publishes its reference
 * rates per euro whoever reads them, and the help says how to read that table.
 */
const ECB_TERMS = ["units per euro", "units to the euro", "euro reference rates"];

/** Identifiers, link targets, anchors and placeholders: names the code answers to, not prose. */
function prose(text: string): string {
  let out = text
    .replace(/^:::figure .*$/gm, " ") // a drawing's id
    .replace(/`[^`]*`/g, " ") // code spans: identifiers, settings, file names
    .replace(/\]\([^)]*\)/g, "] ") // link targets
    .replace(/\{#[^}]*\}/g, " ") // explicit heading anchors
    .replace(/\{\w+\}/g, " ") // interpolation placeholders
    .replace(/https?:\/\/\S+/g, " ")
    // The token class leaves out the separators, so a run of "-_" has one way to match (no backtracking).
    .replace(/\b[A-Za-z0-9-]+(?:[._/][A-Za-z0-9-]+)+\b/g, " "); // dotted or underscored tokens, paths
  for (const { name } of PROPER_NAMES) out = out.split(name).join(" ");
  return out;
}

/** Every British form in `text`, as "found → american". */
function britishIn(text: string): string[] {
  const clean = prose(text);
  const hits: string[] = [];
  for (const { form, american } of BRITISH) {
    for (const m of clean.matchAll(form)) hits.push(`"${m[0]}" → ${american}`);
  }
  return hits;
}

type Tree = { [key: string]: string | string[] | Tree };

function flatten(tree: Tree, prefix = ""): [string, string][] {
  const out: [string, string][] = [];
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string") out.push([path, value]);
    else if (Array.isArray(value)) value.forEach((v, i) => out.push([`${path}[${i}]`, v]));
    else out.push(...flatten(value, path));
  }
  return out;
}

/** The English help as [where, text]: every page, every drawing's label set, the chrome. */
function englishHelp(): [string, string][] {
  const out: [string, string][] = [];
  for (const file of readdirSync(HELP_DIR)
    .filter((f) => f.endsWith(".md"))
    .sort()) {
    readFileSync(join(HELP_DIR, file), "utf8")
      .split("\n")
      .forEach((line, i) => {
        /* A page's search terms, not its prose: a British reader types the British spelling, so a
           page may list it beside the American one and still be found. */
        if (!line.startsWith("keywords:")) out.push([`docs/help/${file}:${i + 1}`, line]);
      });
  }
  const strings = (file: string, src: string) => {
    for (const m of src.matchAll(/"((?:[^"\\\n]|\\.)*)"/g)) out.push([file, m[1] ?? ""]);
  };
  for (const file of readdirSync(FIGURES_DIR)
    .filter((f) => /^[a-z-]+\.tsx$/.test(f))
    .sort()) {
    const labels = /const L = \{([\s\S]*?)\n\} as const;/.exec(
      readFileSync(join(FIGURES_DIR, file), "utf8"),
    );
    if (labels?.[1]) strings(`figures/${file}`, labels[1]);
  }
  strings(
    "help-ui.ts",
    readFileSync(HELP_UI, "utf8")
      .replace(/\/\*[\s\S]*?\*\//g, " ")
      .replace(/\/\/.*$/gm, " "),
  );
  return out;
}

describe("the gate can fail, and leaves names alone", () => {
  it("finds each British form it lists", () => {
    const sample =
      "Categorised by colour, the cancelled cashflow of your current account was recognised " +
      "within a fortnight; analysing its behaviour, the labelled rows stay unticked.";
    expect(britishIn(sample)).toHaveLength(11);
  });

  it("finds tick in every form, and leaves ticket and ticker alone (#1888)", () => {
    const sample =
      "Tick a row, it ticks; ticking it twice unticks it. A ticket, a ticker, a stick.";
    expect(britishIn(sample)).toHaveLength(4);
  });

  it("does not read identifiers, link targets, anchors or placeholders as prose", () => {
    const sample =
      "The `is_excluded_from_cashflow` flag, the cashflow_by_category source, kpi.cashflow, " +
      "[Money flow](money-in-and-out.md#cashflow), ## Cash flow {#cashflow}, {cashflowLabel}\n" +
      ":::figure what-the-review-leaves-unticked";
    expect(britishIn(sample)).toEqual([]);
  });
});

describe("American English in the English source and the English help", () => {
  it("en.json writes no British form", () => {
    const found = flatten(en as unknown as Tree).flatMap(([key, value]) =>
      britishIn(value).map((hit) => `${key}: ${hit}`),
    );
    expect(found, found.join("\n")).toEqual([]);
  });

  it("the English help writes no British form", () => {
    const found = englishHelp().flatMap(([where, text]) =>
      britishIn(text).map((hit) => `${where}: ${hit}`),
    );
    expect(found, found.join("\n")).toEqual([]);
  });
});

describe("the reader's currency is not assumed to be the euro", () => {
  const EURO_WORD = /\beuros?\b/gi;

  it("en.json never names the euro as the reader's currency", () => {
    const found = flatten(en as unknown as Tree).flatMap(([key, value]) =>
      [...prose(value).matchAll(EURO_WORD)].map((m) => `${key}: "${m[0]}"`),
    );
    expect(found, found.join("\n")).toEqual([]);
  });

  it("the English help shows no euro amount and never says euro", () => {
    const found = englishHelp().flatMap(([where, text]) =>
      [
        ...ECB_TERMS.reduce((t, term) => t.split(term).join(" "), prose(text)).matchAll(
          /€|\beuros?\b/gi,
        ),
      ].map((m) => `${where}: "${m[0]}"`),
    );
    expect(found, found.join("\n")).toEqual([]);
  });
});
