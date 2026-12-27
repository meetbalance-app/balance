/**
 * One German word per concept (#495, and since 4 September 2026 the designer's list, #826).
 *
 * German is a day-one launch language and its translation was machine-made a key at a time, so the
 * same object arrived under two or three different words: `Net worth` under `Vermögen` and
 * `Nettovermögen`, `counterparty` under `Gegenpartei` and `Geschäftspartner`, and two column headers
 * for the SAME database field disagreed while the detail panel said a third. A reader cannot tell
 * whether two words mean two things; the app looks like it holds two concepts where it holds one.
 *
 * ANCHORED ON ENGLISH, NOT ON A LIST OF GERMAN KEYS. The table below names an English string per
 * concept; the test finds every key path whose `en.json` value matches, and checks the German at
 * exactly those paths. A frozen list of German key paths would go stale the moment a key was added
 * and would quietly stop covering it — the failure mode being tested for.
 *
 * THE WORDS COME FROM ONE PLACE. Where a concept is in `terms.json` — the designer's word list of
 * 4 September 2026, the single source for NL and DE — the headword and the retired words are read
 * from there (`term`), so this test and `scripts/check_i18n_terms.py` cannot disagree. Concepts the
 * list does not carry (snapshot, savings, connection, buffer, the brand, a stated bound) keep their
 * own headword and reasons here. That is the split: the gate says a retired word may appear
 * NOWHERE; this test says the standing word must appear WHERE THE CONCEPT IS.
 *
 * WHAT IT CANNOT SEE, said plainly so a green run is not read as "the German is good": it checks
 * that one concept does not arrive under two words, and only for the concepts listed. It cannot see
 * a concept nobody listed, nor grammar around a word.
 */
import { describe, expect, it } from "vitest";

import de from "./messages/de.json";
import en from "./messages/en.json";
import terms from "./terms.json";

type Tree = { [key: string]: string | Tree };

function flatten(tree: Tree, prefix = ""): [string, string][] {
  const out: [string, string][] = [];
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string") out.push([path, value]);
    else out.push(...flatten(value, path));
  }
  return out;
}

const EN = new Map(flatten(en as unknown as Tree));
const DE = new Map(flatten(de as unknown as Tree));

type Rejected = { word: RegExp; why: string };
type TermSpec = { word: string; retired: string[]; except?: { phrases?: string[] } };
const TERMS = terms.concepts as Record<string, { de?: TermSpec }>;

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Headword + rejected words for a concept that terms.json carries in German. */
function fromTerms(term: string): { headword: string; rejected: Rejected[]; phrases: string[] } {
  const spec = TERMS[term]?.de;
  if (!spec) throw new Error(`terms.json carries no German entry for "${term}"`);
  return {
    headword: spec.word,
    rejected: spec.retired.map((w) => ({
      word: new RegExp(`(?<![\\wäöüÄÖÜß])${escape(w)}`, "i"),
      why: `retired for "${term}" in terms.json — the designer's list of 4 September 2026 (#826)`,
    })),
    phrases: (spec.except?.phrases ?? []).map((p) => p.toLowerCase()),
  };
}

/**
 * The fourteen concepts, each with the English that identifies its keys and the German that may
 * not appear on them. `why` is the part that survives a rename: a rejected word is rejected for a
 * reason, and without it the next reader restores it as "the more natural German".
 */
const CONCEPTS: {
  concept: string;
  /** Matches the ENGLISH value; every key path that matches is checked. */
  anchor: RegExp;
  /**
   * Key paths the anchor must find — a floor, not a list of what it covers. An anchor that matches
   * something is not an anchor that matches the right thing (see runway / buffer); with a floor, an
   * edit that drops a known surface fails here instead of going quiet.
   */
  mustCover?: string[];
  /** The word this concept is spelled with in German. */
  headword: string;
  /** Words that mean something else, or the same thing under a second name. */
  rejected: Rejected[];
  /** Phrases (lower-cased) in which a rejected word is a different concept and stays. */
  phrases?: string[];
}[] = [
  { concept: "net worth", anchor: /\bnet worth\b/i, ...fromTerms("net worth") },
  {
    concept: "counterparty",
    anchor: /\bcounterpart(y|ies)\b/i,
    ...fromTerms("counterparty"),
  },
  {
    concept: "snapshot",
    anchor: /\bsnapshots?\b/i,
    headword: "Schnappschuss",
    rejected: [{ word: /\bSnapshots?\b/, why: "the English word left untranslated" }],
  },
  { concept: "income", anchor: /^Income$/i, ...fromTerms("income") },
  {
    concept: "savings",
    anchor: /^Savings$/i,
    headword: "Ersparnisse",
    rejected: [
      {
        word: /\bSparquote\b/,
        why: "Sparquote is a percentage; the backend sends an amount (report_planner.py)",
      },
    ],
  },
  { concept: "investments", anchor: /^Investments$/i, ...fromTerms("investments") },
  { concept: "envelope", anchor: /\benvelopes?\b/i, ...fromTerms("envelope") },
  { concept: "cashflow", anchor: /\bcash ?flow\b/i, ...fromTerms("cashflow") },
  {
    concept: "consent / connection",
    anchor: /\bA connection\b/,
    headword: "Verbindung",
    rejected: [
      { word: /\bSitzung\b/, why: "Sitzung is a login session, not a PSD2 authorisation" },
    ],
  },
  {
    concept: "internal transfer",
    anchor: /\binternal transfer\b/i,
    ...fromTerms("internal transfer"),
  },
  { concept: "budgets", anchor: /^Budgets$/i, ...fromTerms("budget") },
  {
    concept: "runway / buffer",
    /* THE ENGLISH SAYS "Buffer" AND THE GERMAN SAYS "Runway" — the loan word travelled the wrong
       way. Anchoring this concept on the English word "runway" found other keys and left the one
       broken key uncovered, which is the exact failure this file is built to avoid: an anchor that
       matches something is not an anchor that matches the right thing. */
    anchor: /\bbuffer\b/i,
    headword: "Puffer",
    rejected: [
      { word: /\bRunway\b/, why: "the English word appears in the GERMAN, beside its own twin" },
    ],
  },
  {
    concept: "the brand name",
    anchor: /\bBalance\b/,
    headword: "Balance",
    rejected: [
      { word: /\bGuthaben\b/, why: "the brand name was translated as if it were a balance" },
    ],
  },
  {
    concept: "a stated bound",
    /* "Showing {shown} of {total}" is how the app admits that the screen holds less than the data.
       German said it two ways (#776): three surfaces in the first person (`Zeige … von …`, a
       narrator) and three in the passive (`… werden angezeigt`, the screen). The passive is the
       app's voice — measured 2026-09-03, `ich` stands on 13 German keys and every one is either
       the copilot persona (3) or the user's own words on a button or a suggested question (10);
       the narrator never says "I". The English opens with "Showing" and states an "of"; a seventh
       surface written that way is covered without being listed. */
    anchor: /^showing\b.*\bof\b/i,
    mustCover: [
      "accountsPanel.partialPeriod",
      "reports.builderUi.drilldownShowing",
      "reports.builderUi.sankeyFlowsShown",
      "transactions.duplicatesShownOf",
    ],
    headword: "angezeigt",
    rejected: [
      {
        word: /\b[Zz]eige\b/,
        why: "the first person — a narrator showing, where the screen shows",
      },
      {
        word: /\b(ich|wir)\b/i,
        why: "the narrator never says I or we; only the copilot persona and the user's own words do",
      },
    ],
  },
];

describe("German spells one concept with one word", () => {
  it("covers fourteen concepts, and every anchor still matches something", () => {
    expect(CONCEPTS.length).toBe(14);
    for (const { concept, anchor, mustCover } of CONCEPTS) {
      const hits = [...EN].filter(([, value]) => anchor.test(value)).map(([path]) => path);
      expect(hits.length, `no English string matches the anchor for "${concept}"`).toBeGreaterThan(
        0,
      );
      for (const path of mustCover ?? []) {
        expect(hits, `the anchor for "${concept}" no longer finds ${path}`).toContain(path);
      }
    }
  });

  it("the concepts read from terms.json really are in it, with a German word", () => {
    for (const term of [
      "net worth",
      "counterparty",
      "income",
      "investments",
      "envelope",
      "cashflow",
      "internal transfer",
      "budget",
    ]) {
      expect(TERMS[term]?.de?.word, `terms.json lost the German word for "${term}"`).toBeTruthy();
    }
  });

  for (const { concept, anchor, headword, rejected, phrases } of CONCEPTS) {
    it(`${concept} is always "${headword}"`, () => {
      const offenders: string[] = [];
      for (const [path, english] of EN) {
        if (!anchor.test(english)) continue;
        const german = DE.get(path);
        if (!german) continue;
        if ((phrases ?? []).some((p) => german.toLowerCase().includes(p))) continue;
        for (const { word, why } of rejected) {
          if (word.test(german)) offenders.push(`${path}: "${german}"  — ${why}`);
        }
      }
      expect(
        offenders,
        `"${concept}" arrives under more than one German word:\n  ${offenders.join("\n  ")}`,
      ).toEqual([]);
    });
  }
});
