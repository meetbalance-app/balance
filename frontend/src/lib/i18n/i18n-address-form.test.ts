/**
 * One register per language (#829, #505).
 *
 * `de.json` addressed the reader both ways at once: 213 values said `Sie`, 90 said `du`, and the
 * split followed no screen, no namespace and no rule — `settings.sessions.description` said "Ihre
 * Bank" while `accountsPanel.singleConsentHint`, describing the same PSD2 link, said "Nutze".
 * A reader who sees `Verbinden Sie Ihr Konto` on one screen and `Verbinde dein Konto` on the next
 * is reading two products. Dutch had the same shape at 7 against 245.
 *
 * Which register it is was never an engineering question, and #829 settled it from the owner's own
 * words: German `du`, because that is what he wrote on the landing page; Dutch `je`, because that
 * is what his hand-written `nl.json` says 245 times. This file only holds the decision in place.
 *
 * THE RULE LIVES WITH THE PIPELINE, not here — the same arrangement as the spelling rules (#683).
 * `i18n-translate.mjs` asks it of one value BEFORE writing it, so a formal German translation is
 * retried and then refused; this file asks it of every value afterwards. One copy, so a repair to
 * either reaches both.
 *
 * WHAT IT DOES NOT COVER, so a green run is not read as "the app speaks one way". Its scope is
 * `messages/*.json` and nothing else. The landing page carries its own German (`landing/src/copy.ts`
 * — measured 95 informal against 0 formal address; its one `Sie` is the app, with `Die App` as the
 * sentence before it) and the backend's `report_export_i18n.json` holds column labels rather than
 * sentences (measured: 0). Neither is read here, and neither would be caught if it drifted.
 *
 * AND IT ASKS THE OTHER HALF TOO. A file that carried neither register — every sentence written
 * around the reader — would pass "no formal address" perfectly while saying nothing. So each ruled
 * locale must also be measurably IN its register. Absence is not excellence.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import {
  addressRegister,
  addressRuledLocales,
  formalAddress,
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

function entriesOf(locale: string): [string, string][] {
  return flatten(JSON.parse(readFileSync(join(MESSAGES, `${locale}.json`), "utf8")) as Tree);
}

/** How the informal register shows up, per locale — the counter-question to "no formal form". */
const INFORMAL: Record<string, RegExp> = {
  de: /\b[Dd](?:u|ich|ir|ein\w*)\b/,
  nl: /\b[Jj](?:e|ij|ou|ouw)\b/,
};

/** Values that reached the reader in the wrong register, before the pass that removed them. */
const GOT_THROUGH: [string, string][] = [
  ["de", "Verbinden Sie Ihr Konto"],
  ["de", "Etwas ist schief gelaufen. Bitte versuchen Sie es erneut."],
  ["de", "Das Dashboard zeigt generierte Beispieldaten, nicht Ihre echten Finanzen."],
  ["de", "Kein Passkey registriert. Melden Sie sich mit Ihrem Passwort an."],
  // Grammatically "their PDFs", and indistinguishable from formal address at the start of a
  // sentence. Rewritten rather than exempted — see the rule's own comment.
  [
    "de",
    "{count} archivierte Berichte löschen? Ihre gespeicherten PDFs werden vom Server entfernt.",
  ],
  ["nl", "Controleer de transacties en voorkom dubbele boekingen voordat u ze importeert."],
  ["nl", "Wilt u dit gearchiveerde rapport verwijderen?"],
  ["nl", "Geeft interne overboekingen tussen uw eigen rekeningen weer."],
];

describe("each locale addresses the reader one way", () => {
  const locales = addressRuledLocales();

  it("rules the two locales whose register was actually decided", () => {
    expect(locales.sort()).toEqual(["de", "nl"]);
  });

  it.each(locales)("%s carries no formal address form", (locale) => {
    const found: string[] = [];
    for (const [key, value] of entriesOf(locale)) {
      for (const { hits, what } of formalAddress(value, locale)) {
        found.push(`${key}: ${hits.join(", ")} — ${what}\n      ${value}`);
      }
    }
    expect(
      found,
      `${locale}.json addresses the reader formally in ${found.length} value(s):\n  ${found.join("\n  ")}`,
    ).toEqual([]);
  });

  it.each(locales)(
    "%s is measurably IN its own register, not merely free of the other",
    (locale) => {
      const pattern = INFORMAL[locale];
      expect(pattern, `no informal pattern known for ${locale}`).toBeDefined();
      const carrying = entriesOf(locale).filter(([, value]) => pattern!.test(value));
      // A floor, not the measurement: de stood at 234 and nl at 245 when this was written. Well
      // clear of both, so an ordinary edit does not move it, and far above what a file that had
      // quietly stopped addressing the reader could reach.
      expect(
        carrying.length,
        `${locale}.json says "${addressRegister(locale)}" in only ${carrying.length} value(s)`,
      ).toBeGreaterThan(150);
    },
  );

  it.each(GOT_THROUGH)("catches what reached the reader: %s — %s", (locale, value) => {
    expect(formalAddress(value, locale).length).toBeGreaterThan(0);
  });

  it("says nothing about a locale whose register was never decided", () => {
    // Formal French, formal Spanish, formal Italian — all correct, none of them this rule's business.
    expect(formalAddress("Connectez votre compte bancaire", "fr")).toEqual([]);
    expect(formalAddress("Conecte su cuenta bancaria", "es")).toEqual([]);
    expect(formalAddress("Colleghi il Suo conto bancario", "it")).toEqual([]);
  });
});
