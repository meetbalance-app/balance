/**
 * An ambiguous English word arrives in the sense this app means (#756).
 *
 * The English source reads fine to everyone who edits it, which is exactly why nothing in the repo
 * could notice that `Upcoming bills` had become a draft law: "Anstehende Gesetzesvorlagen",
 * "Projets de loi à venir", "Próximos proyectos de ley", "Kommande lagförslag" — four of the four
 * locales checked, the copilot telling readers about legislation where their standing charges
 * belong. `Stock` came back as "Porcentaje" (a percentage) and "Andel" (a portion); `Balance date`
 * as "Bilanz-Datum" (a balance SHEET) and "Balansdatum"; `net result` as "Endergebnis" (the "net"
 * gone). Every gate beside them was green: the keys existed in all locales, the placeholders were
 * intact, the script was the right one.
 *
 * THE SHAPE OF THE DEFECT bounds this file. It goes wrong where the NON-financial sense is the
 * ordinary one in everyday language — `bill`, `stock` — and held where the financial sense is the
 * ordinary one: `account` was right in 12 of 12 pairs sampled, `charge`, `credit`, `close`,
 * `current` and `share` 0 wrong. So the table below is not "every ambiguous word" but the ones
 * where ordinary usage pulls the other way, and it is the mirror of the instruction in
 * `scripts/i18n-translate.mjs`: an instruction is a request, a gate is the thing that holds.
 *
 * ANCHORED ON ENGLISH, NOT ON A LIST OF KEY PATHS, as `de-concept-consistency.test.ts` is: each
 * concept names the English that identifies its keys, and the locale is checked at exactly those
 * paths, so a key added tomorrow is covered the day it is added. A frozen list of paths would go
 * stale the moment a key was added and would quietly stop covering it.
 *
 * WHAT IT CANNOT SEE, said plainly so a green run is not read as "the translations are right": it
 * rejects a word that carries ANOTHER sense; it cannot tell whether the chosen word is the best
 * one, and a wrong sense spelled with a word nobody listed here is invisible to it. Dutch is not
 * checked — `nl` is written by hand and is nobody's machine output.
 */
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const MESSAGES = join(dirname(fileURLToPath(import.meta.url)), "messages");

/** Filled by hand, never by the translator; the defect this file guards against is the translator's. */
const HAND_MAINTAINED = new Set(["nl"]);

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

function readLocale(code: string): Map<string, string> {
  const raw = readFileSync(join(MESSAGES, `${code}.json`), "utf8");
  return new Map(flatten(JSON.parse(raw) as Tree));
}

/** Every locale the translator fills — read from the directory, never listed by hand. */
const MACHINE_LOCALES = readdirSync(MESSAGES)
  .filter((file) => file.endsWith(".json"))
  .map((file) => file.replace(/\.json$/, ""))
  .filter((code) => code !== "en" && !HAND_MAINTAINED.has(code))
  .sort();

const EN = readLocale("en");
const LOCALES = new Map(MACHINE_LOCALES.map((code) => [code, readLocale(code)]));

/** A word that carries a sense other than the one the English means here. */
type WrongSense = { word: RegExp; means: string };

/**
 * `means` is the part that survives a rename: a rejected word is rejected for a reason, and
 * without it the next reader restores it as "the more natural word". Regexes are stems where the
 * language inflects (`zákon` covers `návrh zákona`), and `\b` is used only on ASCII letters — it
 * does not see a boundary next to `é`, `ą` or any Cyrillic or Greek letter.
 */
const CONCEPTS: {
  concept: string;
  /** Matches the ENGLISH value; every key path that matches is checked. */
  anchor: RegExp;
  /** Whether every machine-translated locale must have an entry below. */
  everyLocale: boolean;
  wrong: Record<string, WrongSense[]>;
}[] = [
  {
    concept: "a bill is a charge that falls due",
    anchor: /\bbills?\b/i,
    everyLocale: true,
    wrong: {
      bg: [{ word: /законопроект/i, means: "a draft law" }],
      cs: [{ word: /zákon/i, means: "a law; návrh zákona is a draft law" }],
      da: [{ word: /lovforslag/i, means: "a draft law" }],
      de: [
        { word: /Gesetz/, means: "a law; Gesetzesvorlage and Gesetzentwurf are draft laws" },
        { word: /Banknote|Geldschein/, means: "a banknote" },
      ],
      el: [{ word: /νομοσχέδι/i, means: "a draft law" }],
      es: [
        { word: /\bley\b/i, means: "a law; proyecto de ley is a draft law" },
        { word: /billete/i, means: "a banknote" },
      ],
      et: [{ word: /eelnõu/i, means: "a draft law" }],
      fi: [{ word: /lakiesity|lakiehdotu/i, means: "a draft law" }],
      fr: [
        { word: /\bloi\b/i, means: "a law; projet de loi is a draft law" },
        { word: /billet/i, means: "a banknote" },
      ],
      hu: [{ word: /törvény/i, means: "a law; törvényjavaslat is a draft law" }],
      it: [{ word: /\blegge\b/i, means: "a law; disegno di legge is a draft law" }],
      lt: [{ word: /įstatym/i, means: "a law; įstatymo projektas is a draft law" }],
      lv: [{ word: /likum/i, means: "a law; likumprojekts is a draft law" }],
      nb: [{ word: /lovforslag/i, means: "a draft law" }],
      pl: [
        {
          // Not a bare stem: `ustaw` is also the imperative of `ustawić` (to set).
          word: /\bustaw[ay]\b|\bustawę|projekt\S* ustaw/i,
          means: "a law; projekt ustawy is a draft law",
        },
      ],
      pt: [{ word: /\blei\b/i, means: "a law; projeto de lei is a draft law" }],
      ro: [{ word: /\blege\b/i, means: "a law; proiect de lege is a draft law" }],
      sk: [{ word: /zákon/i, means: "a law; návrh zákona is a draft law" }],
      sl: [{ word: /zakon/i, means: "a law; predlog zakona is a draft law" }],
      sv: [{ word: /lagförslag|proposition/i, means: "a draft law" }],
    },
  },
  {
    concept: "a stock is a share in a company",
    anchor: /\bstocks?\b/i,
    everyLocale: true,
    wrong: {
      bg: [
        {
          word: /наличност|склад|запас|процент|дял/i,
          means: "inventory, a percentage or a portion",
        },
      ],
      cs: [{ word: /zásob|sklad|procent|podíl/i, means: "inventory, a percentage or a portion" }],
      da: [
        { word: /lager|beholdning|procent|andel/i, means: "inventory, a percentage or a portion" },
      ],
      de: [
        {
          word: /Lager|Bestand|Vorrat|Prozent|Anteil/,
          means: "inventory, a percentage or a portion",
        },
      ],
      el: [
        { word: /αποθέμ|απόθεμα|ποσοστ|μερίδι/i, means: "inventory, a percentage or a portion" },
      ],
      es: [
        {
          word: /existencia|inventario|porcentaje|proporción/i,
          means: "inventory or a percentage",
        },
      ],
      et: [
        {
          word: /laovaru|\bladu|protsent|osakaal/i,
          means: "inventory, a percentage or a proportion",
        },
      ],
      fi: [{ word: /varasto|prosentti|osuus/i, means: "inventory, a percentage or a portion" }],
      fr: [
        {
          word: /\bstock|inventaire|pourcentage|\bpart\b/i,
          means: "inventory, a percentage or a fund unit",
        },
      ],
      hu: [
        {
          word: /készlet|raktár|százalék|hányad|\brész\b/i,
          means: "inventory, a percentage or a portion",
        },
      ],
      it: [{ word: /scort|magazzin|giacenz|percentual/i, means: "inventory or a percentage" }],
      lt: [{ word: /atsarg|sandėl|procent|\bdal/i, means: "inventory, a percentage or a portion" }],
      lv: [
        { word: /krājum|noliktav|procent|daļa/i, means: "inventory, a percentage or a portion" },
      ],
      nb: [
        { word: /lager|beholdning|prosent|andel/i, means: "inventory, a percentage or a portion" },
      ],
      pl: [
        { word: /zapas|magazyn|procent|udział/i, means: "inventory, a percentage or a portion" },
      ],
      pt: [
        {
          word: /estoque|\bstock|inventário|percentagem|porcentagem/i,
          means: "inventory or a percentage",
        },
      ],
      ro: [{ word: /\bstoc|procent|cot[ăa]\b/i, means: "inventory, a percentage or a quota" }],
      sk: [{ word: /zásob|sklad|percent|podiel/i, means: "inventory, a percentage or a portion" }],
      sl: [{ word: /zalog|skladišč|odstot|delež/i, means: "inventory, a percentage or a portion" }],
      sv: [{ word: /\bandel|lager|procent/i, means: "a portion, inventory or a percentage" }],
    },
  },
  {
    concept: "a balance date is the day an ACCOUNT balance is true for",
    anchor: /\bbalance date\b/i,
    everyLocale: false,
    wrong: {
      cs: [
        {
          word: /rozvah|bilanc/i,
          means: "a balance sheet; the account figure is zůstatek or saldo",
        },
      ],
      de: [{ word: /Bilanz/, means: "a balance sheet; the account figure is Saldo" }],
      el: [
        { word: /ισολογισμ/i, means: "a balance sheet; the account figure is υπόλοιπο" },
        { word: /ημερολογ/i, means: "a calendar; the word for the balance is gone" },
      ],
      es: [
        {
          word: /\bbalance\b/i,
          means: "a balance sheet, or the product name; the account figure is saldo",
        },
      ],
      fi: [{ word: /\btase\b/i, means: "a balance sheet; the account figure is saldo" }],
      fr: [{ word: /bilan/i, means: "a balance sheet; the account figure is solde" }],
      hu: [{ word: /mérleg/i, means: "a balance sheet; the account figure is egyenleg" }],
      it: [{ word: /bilancio/i, means: "a balance sheet; the account figure is saldo" }],
      pl: [{ word: /bilans/i, means: "a balance sheet; the account figure is saldo" }],
      pt: [{ word: /balanço/i, means: "a balance sheet; the account figure is saldo" }],
      ro: [{ word: /bilanț/i, means: "a balance sheet; the account figure is sold" }],
      sk: [{ word: /súvah|bilanc/i, means: "a balance sheet; the account figure is zostatok" }],
      sv: [{ word: /Balans/, means: "a balance sheet; the account figure is saldo" }],
    },
  },
  {
    concept: "a net result keeps its net",
    anchor: /\bnet result\b/i,
    everyLocale: false,
    wrong: {
      de: [{ word: /Endergebnis/, means: "a final result; the net is gone" }],
    },
  },
];

describe("an ambiguous English word arrives in the sense this app means", () => {
  it("names every machine-translated locale where it must, and every anchor still matches something", () => {
    expect(MACHINE_LOCALES.length).toBe(20);
    for (const { concept, anchor, everyLocale, wrong } of CONCEPTS) {
      const hits = [...EN].filter(([, value]) => anchor.test(value));
      expect(hits.length, `no English string matches the anchor for "${concept}"`).toBeGreaterThan(
        0,
      );
      const named = Object.keys(wrong).sort();
      const unknown = named.filter((code) => !LOCALES.has(code));
      expect(unknown, `"${concept}" names a locale that has no message file`).toEqual([]);
      if (everyLocale) {
        expect(named, `"${concept}" leaves a machine-translated locale unchecked`).toEqual(
          MACHINE_LOCALES,
        );
      }
    }
  });

  for (const { concept, anchor, wrong } of CONCEPTS) {
    it(`${concept} — never the other sense`, () => {
      const offenders: string[] = [];
      for (const [code, senses] of Object.entries(wrong)) {
        const locale = LOCALES.get(code);
        if (!locale) continue;
        for (const [path, english] of EN) {
          if (!anchor.test(english)) continue;
          const value = locale.get(path);
          if (!value) continue;
          for (const { word, means } of senses) {
            if (word.test(value)) offenders.push(`${code} ${path}: "${value}"  — ${means}`);
          }
        }
      }
      expect(
        offenders,
        `"${concept}" arrives in another sense:\n  ${offenders.join("\n  ")}`,
      ).toEqual([]);
    });
  }
});
