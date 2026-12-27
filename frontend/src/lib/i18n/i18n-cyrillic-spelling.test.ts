/**
 * A Cyrillic locale must be spelled in its own language (#566).
 *
 * The foreign-script check inside `i18n:check` has fired once, correctly: two Czech strings came
 * back in Russian (#443). It found them because Czech is Latin and Russian is Cyrillic — two
 * alphabets, a difference a regex can see. Bulgarian is Cyrillic too, and there it sees nothing.
 *
 * Measured on this tree before this test existed, with every gate green — the key exists in all 22
 * locales, the placeholders are intact, the script is Cyrillic as it should be:
 *
 *   settings.system.restartSent               `Бэкендът`      (э is not a Bulgarian letter)
 *   settings.notifications.manualUrlHint      `вставете`      (Russian stem; the file says оставете/поставете)
 *   reports.builderUi.widgetQuestionChanged   `не са были`    (ы is not a Bulgarian letter)
 *   reports.builderUi.templateLibraryOpening  `добавьте`      (Russian imperative; the file says добавете 10×)
 *   reports.builderUi.metricAdded             `Добавлено`     (Russian participle)
 *   scenarioOverlay.eventsExpanded_plural     `события`       (Russian; the file says събития 5×)
 *   mobile.emptyIncomeSources                 `можете назвать` (a Russian infinitive; Bulgarian has none)
 *
 * Three of those seven arrived in the reports round of 26–27 August, which is the point: this is
 * not a historical mess but an ongoing intake, and every gate beside it was green each time.
 *
 * NOT A SPELL-CHECKER, AND NO DICTIONARY. Two rules, both countable:
 *
 *  A · letters the language does not have. Bulgarian has no `ы`, `э` or `ё`, and its `ь` occurs
 *    only in `ьо`. Any other occurrence is Russian orthography. This is a fact about the alphabet,
 *    so it carries no allowlist.
 *
 *  B · the file disagreeing with ITSELF. A word spelled two ways in one file, where one spelling
 *    occurs exactly once and the other several times, is the singleton being wrong — the same
 *    shape as `de-concept-consistency.test.ts`, sharper here because it is spelling and not word
 *    choice. It fires without knowing what either word means.
 *
 * WHAT IT CANNOT SEE, so a green run is not read as "the Bulgarian is good". A Russian word that
 * is not a near-miss of its Bulgarian counterpart — `сервис` for `услуга`, three times in this
 * file — is invisible to both rules, and only a dictionary would find it. So is a wrong spelling
 * used consistently: `трансакции` stands 16 times against `транзакции`'s 112, and rule B is
 * deliberately silent on it, because a form used sixteen times is a decision to make rather than a
 * slip to correct. Both are stated in #566 rather than hidden behind a green run.
 *
 * AND THE SET IS ONE, NOT FOUR. #566 named bg, ru, sr and uk; this repo ships bg alone. The test
 * reads the locale directory, so a Cyrillic locale added later is covered without an edit here.
 */
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

// THE RULES LIVE WITH THE PIPELINE, not here (#683). The same two questions are asked at two
// moments: `i18n-translate.mjs` asks them of one value before writing it, this file asks them of
// every file afterwards. One copy, so a repair to either reaches both.
import {
  foreignLetters,
  lettersRuledLocales,
  selfDisagreements as selfDisagreementsOf,
  wordCounts,
} from "../../../scripts/lib/i18n-spelling.mjs";

const MESSAGES = join(dirname(fileURLToPath(import.meta.url)), "messages");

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

/** Every locale whose text is Cyrillic — read from the directory, never listed by hand. */
function cyrillicLocales(): string[] {
  const out: string[] = [];
  for (const file of readdirSync(MESSAGES)) {
    if (!file.endsWith(".json") || file === "en.json") continue;
    const raw = readFileSync(join(MESSAGES, file), "utf8");
    const cyrillic = (raw.match(/[Ѐ-ӿ]/g) ?? []).length;
    if (cyrillic > raw.length / 20) out.push(file.replace(/\.json$/, ""));
  }
  return out;
}

function entriesOf(locale: string): [string, string][] {
  return flatten(JSON.parse(readFileSync(join(MESSAGES, `${locale}.json`), "utf8")) as Tree);
}

/**
 * Rule B's exemptions: minimal pairs that are BOTH right, with the reason each survives.
 *
 * Keyed on the pair itself rather than on a key path or a line number, so nothing here goes stale
 * when a string moves. An entry that no longer matches anything fails the test — an allowlist that
 * cannot go stale is the only kind worth having.
 */
const ALLOWED: Record<string, string> = {
  "bg:оставите|оставете": "subjunctive against imperative — both are ordinary Bulgarian",
  "bg:погледни|последни": "different words: look against last",
  "bg:останете|оставете":
    "different verbs: remain (you will never remain locked out) against leave — the two-step panel of 21 September (#1235) brought the first, once",
  "bg:отговоря|отговаря":
    "different verbs: answer (the copilot cannot answer) against match (nothing matches these filters) — the activity log's empty state of 19 September made the first a singleton",
  "bg:изчистено|изчислено":
    "different verbs: cleared (the activity log's \u2018everything is cleared\u2019) against calculated (what you usually spend, calculated as an aligned mean) — her wording of 22 September (#1291) rewrote the reset dialog, which held the file's second \u2018изчистено\u2019, and left the first one standing alone",
  "bg:включете|включите":
    "one verb, two moods, both right: the imperative \u2018Включете\u2019 (switch on — the forecast's \u2018if on\u2019 line) against the subjunctive \u2018докато не го включите\u2019 (until you switch it on — the category proposals of #1310, which pushed the second form past the first)",
};

type Pair = { rare: string; common: string; commonCount: number };

/** The whole-file question, over one locale. */
function selfDisagreements(locale: string): Pair[] {
  return selfDisagreementsOf(wordCounts(entriesOf(locale).map(([, value]) => value)));
}

describe("Cyrillic locales are spelled in their own language", () => {
  const locales = cyrillicLocales();

  it("finds the Cyrillic locales by reading the directory", () => {
    expect(locales).toContain("bg");
  });

  // THE ALPHABET HALF IS NOT CYRILLIC-ONLY, and the file name is kept only because #566's
  // acceptance sentence names it. Romanian's cedilla is the same kind of fact as Bulgarian's `ы` —
  // a letter the alphabet does not contain — so this half runs over every locale whose alphabet has
  // been measured (#684). The self-disagreement half below stays Cyrillic: its exemption list is.
  it.each(lettersRuledLocales())("%s uses no letter its alphabet does not have", (locale) => {
    const found: string[] = [];
    for (const [key, value] of entriesOf(locale)) {
      for (const { hits, what } of foreignLetters(value, locale)) {
        found.push(`${key}: ${hits.join(", ")} — ${what}\n      ${value}`);
      }
    }
    expect(
      found,
      `${locale}.json carries letters from another language:\n  ${found.join("\n  ")}`,
    ).toEqual([]);
  });

  it.each(locales)("%s does not spell one word two ways", (locale) => {
    const found = selfDisagreements(locale).filter(
      (p) => !(`${locale}:${p.rare}|${p.common}` in ALLOWED),
    );
    const report = found.map(
      (p) => `${p.rare} (1×) against ${p.common} (${p.commonCount}×) — the singleton is the error`,
    );
    expect(report, `${locale}.json disagrees with itself:\n  ${report.join("\n  ")}`).toEqual([]);
  });

  it("carries no exemption that has stopped matching", () => {
    const live = new Set<string>();
    for (const locale of locales) {
      for (const p of selfDisagreements(locale)) live.add(`${locale}:${p.rare}|${p.common}`);
    }
    const stale = Object.keys(ALLOWED).filter((k) => !live.has(k));
    expect(
      stale,
      `exemptions that no longer match anything — delete them:\n  ${stale.join("\n  ")}`,
    ).toEqual([]);
  });

  it("prints what it exempted, so a green run still shows its work", () => {
    const lines = Object.entries(ALLOWED).map(([pair, why]) => `  ${pair}  —  ${why}`);
    console.log(`[i18n-cyrillic] ${lines.length} exempted pair(s):\n${lines.join("\n")}`);
    expect(lines.length).toBeGreaterThan(0);
  });
});
