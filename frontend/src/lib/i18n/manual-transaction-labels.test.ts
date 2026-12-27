/**
 * The manual-transaction form says the same four things in every language (#464).
 *
 * THE ENGLISH SOURCE WAS REPAIRED AND NOTHING FOLLOWED IT. `buildFromSource` in
 * `scripts/i18n-translate.mjs` fills a key only when the existing value is null, so correcting
 * `en.json` reaches no other file and no rerun of `npm run i18n:translate` ever will. Twenty
 * locales therefore kept a first-pass translation of an earlier English wording, and the errors
 * are not stylistic: `de` offered "Rechnung" (an invoice) for an account and "Gegner" (an
 * opponent) for a counterparty, `fr` "Adversaire", `ro` "Adversar".
 *
 * TWO RULES, AND THEY FAIL DIFFERENTLY.
 *
 * 1 · NO CURRENCY CODE IN THE AMOUNT LABEL. Twenty files carried `(EUR)` while
 *     `create_manual_transaction` stores the amount in the ACCOUNT's own currency — so the label
 *     was not merely redundant, it was wrong for anybody holding a second currency. English and
 *     Dutch say "Amount" / "Bedrag" and name no currency at all.
 *
 * 2 · NO INVOICE OR OPPONENT WORD in the three noun labels. The stem list below is FROZEN and
 *     hand-checked, and it deliberately leaves out the words that are ambiguous in their own
 *     language rather than wrong: `sąskaita` (lt), `számla` (hu), `račun` (sl) and `rachunek` (pl)
 *     all mean both "invoice" and "bank account", and banks in those countries use them for
 *     accounts. Listing them would assert a preference where there is no defect. What is listed
 *     is only what cannot mean an account: an invoice in a language that has a separate word for
 *     an account, or an adversary in any language at all.
 *
 * The stems are matched case-insensitively against the locale's own text, so a list that grows
 * must stay this narrow — a stem that fires on a correct value turns this into a test somebody
 * switches off.
 */
import { describe, expect, it } from "vitest";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const MESSAGES = join(process.cwd(), "src/lib/i18n/messages");

/**
 * Every locale file, so a new language is measured the day it is added.
 *
 * `^[a-z]{2}\.json$` AND NOT `.endsWith(".json")`. The provenance trail briefly lived in this
 * directory and the first version of this test read it as a 23rd language, reporting two failures
 * against a file with no `transactions` block. The trail has since moved out — in here every
 * `.json` means "this is a language" and that convention is worth keeping unambiguous — but the
 * narrow filter stays: it is free, and it covers whatever else lands here by accident. The count
 * assertion below is what turns a filter that is too narrow into a failure rather than a silence.
 */
const LOCALES = readdirSync(MESSAGES)
  .filter((f) => /^[a-z]{2}\.json$/.test(f))
  .map((f) => f.replace(/\.json$/, ""))
  .sort();

const load = (locale: string) =>
  JSON.parse(readFileSync(join(MESSAGES, `${locale}.json`), "utf8")) as {
    transactions?: Record<string, string | null>;
  };

/** A three-letter code in brackets, which is how every one of the twenty spelled it. */
const CURRENCY_CODE = /\(\s*[A-Z]{3}\s*\)/;

/**
 * Words that cannot mean "account" in the language they appear in, or cannot mean "counterparty"
 * in any language. Frozen: see the note above for what is deliberately absent.
 */
const WRONG_SENSE = [
  // an invoice, in a language whose word for a bank account is a different one
  "rechnung", // de — Konto
  "abrechnung", // de
  "factur", // es/fr/pt/ro — Cuenta / Compte / Conta / Cont
  "fattur", // it — Conto
  "faktur", // sk/sv — Účet / Konto
  "lasku", // fi — Tili
  "arve", // et — Konto
  "rēķin", // lv — Konts
  "regning", // da/nb — Konto
  "räkning", // sv — Konto
  // an adversary, which is nobody's counterparty
  "gegner",
  "adversar", // fr adversaire, ro adversar
  "protihráč",
  "protihrac",
  "priešinink",
  "pretinie",
  "ellenfél",
  "αντίπαλ",
  "противник",
  "przeciwn",
];

describe("the manual-transaction labels say the same thing in every language", () => {
  it("has all 22 locale files to measure", () => {
    // The assertion is worthless if the directory read came back short.
    expect(LOCALES.length, `found ${LOCALES.join(", ")}`).toBe(22);
  });

  for (const locale of LOCALES) {
    it(`${locale}: names no currency in the amount label`, () => {
      const amount = load(locale).transactions?.manualAmount;
      expect(amount, `${locale} has no transactions.manualAmount`).toBeTruthy();
      expect(
        CURRENCY_CODE.test(amount!),
        `${locale} labels the amount "${amount}" — the amount is stored in the account's own currency`,
      ).toBe(false);
    });

    it(`${locale}: calls an account an account, and a counterparty a counterparty`, () => {
      const t = load(locale).transactions ?? {};
      for (const key of ["manualAccount", "manualNoAccounts", "manualCounterparty"] as const) {
        const value = t[key];
        expect(value, `${locale} has no transactions.${key}`).toBeTruthy();
        const hit = WRONG_SENSE.find((stem) => value!.toLowerCase().includes(stem));
        expect(
          hit,
          `${locale}.${key} = "${value}" carries "${hit}", which is an invoice or an opponent`,
        ).toBeUndefined();
      }
    });
  }
});
