/**
 * Three sentences that said more, or less, than the code does (#2003). English is the source and
 * Dutch is hand-written, so both are read; the other twenty follow the English.
 *
 * 1 · THE IMPORT ROUTE'S FORMATS. Since #1799 every country without a bank link is offered the
 *     import, and its line read "CSV, CAMT.053, MT940, OFX or pdf": the only PDFs the import reads
 *     are two Dutch banks' (`bank_importers.py`). The line names only what every country imports.
 * 2 · THE SIMPLEFIN DISCONNECT. Disconnecting forgets the access here and revokes nothing at
 *     SimpleFIN Bridge (`simplefin_sync.disconnect`); the English confirm said "The access itself
 *     is revoked at SimpleFIN Bridge", which reads as if Balance did it. It tells the reader to, as
 *     the hint beside the button and the line after it do.
 * 3 · THE CASH-FLOW SCOPE. Its description said "payment accounts only"; the scope reads every
 *     account but the hand-kept and the hidden ones (`report_scope._payment_account_ids`), linked
 *     savings and cards included.
 * 4 · THE RULE TESTER'S TIME-OUT (#2121). It blamed a repeat inside a repeat, like (a+)+, but
 *     `/rules/test` refuses that shape with `rules.nested_repeat` before it scans a row, so a
 *     reader who sees the time-out never typed it. It names what can still time out.
 * 5 · THE BASE-CURRENCY HINT (#2121). It said the base stays with the country until the first
 *     account, asset or transaction; a budget fixes it too (`base_currency.ledger_has_data`).
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { IMPORT_ACCEPT_ATTR } from "@/components/dashboard/import-file-support";

const MESSAGES = join(process.cwd(), "src/lib/i18n/messages");

type Messages = {
  onboarding: Record<string, string>;
  settings: {
    simplefin: Record<string, string>;
    rules: Record<string, string>;
    region: Record<string, string>;
  };
  reports: { builderUi: { scopeDetail: Record<string, string> } };
};

const load = (locale: string) =>
  JSON.parse(readFileSync(join(MESSAGES, `${locale}.json`), "utf8")) as Messages;

/** The formats every country's statements can come in, and the extension each arrives with. */
const EVERYWHERE: Record<string, string> = {
  CSV: ".csv",
  "CAMT.053": ".xml",
  MT940: ".mt940",
  OFX: ".ofx",
  QFX: ".qfx",
};

describe("the import route's formats", () => {
  it.each([
    ["en", " or "],
    ["nl", " of "],
  ])("%s names only formats every country imports", (locale, or) => {
    const line = load(locale).onboarding.routeImportFormats ?? "";
    const named = line.split(", ").flatMap((part) => part.split(or));
    expect(named.length).toBeGreaterThan(1);
    for (const format of named) {
      expect(Object.keys(EVERYWHERE), `${locale}: “${format}” in “${line}”`).toContain(format);
      expect(IMPORT_ACCEPT_ATTR.split(",")).toContain(EVERYWHERE[format]);
    }
  });
});

describe("the SimpleFIN disconnect", () => {
  it.each(["disconnectHint", "disconnectMessage", "disconnected"])(
    "en %s tells the reader to revoke the access at SimpleFIN Bridge",
    (key) => {
      expect(load("en").settings.simplefin[key]).toContain("Revoke the access at SimpleFIN Bridge");
    },
  );
});

describe("the cash-flow scope", () => {
  it.each([
    ["en", "hand-kept", "hidden"],
    ["nl", "handmatig bijgehouden", "verborgen"],
  ])("%s names the accounts it leaves out", (locale, handKept, hidden) => {
    const detail = load(locale).reports.builderUi.scopeDetail.cashflow;
    expect(detail).toContain(handKept);
    expect(detail).toContain(hidden);
  });
});

describe("the rule tester's time-out", () => {
  it.each(["en", "nl"])(
    "%s does not blame a pattern the tester refuses before it scans",
    (locale) => {
      const hint = load(locale).settings.rules.testTimedOut;
      expect(hint).not.toContain("(a+)+");
      expect(hint).toContain(".*a.*b.*c");
    },
  );
});

describe("the base-currency hint", () => {
  it.each([
    ["en", "country", ["account", "asset", "transaction", "budget"]],
    ["nl", "land", ["rekening", "bezitting", "transactie", "begroting"]],
  ])("%s names a budget among what fixes the base", (locale, country, kinds) => {
    // The sentence that says when the base stops following the country: the one before it
    // names budgets as something the base applies to, not as something that fixes it.
    const hint = load(locale).settings.region.baseCurrencyHint ?? "";
    const when = hint.split(". ").find((sentence) => sentence.includes(country)) ?? "";
    for (const kind of kinds) expect(when, when).toContain(kind);
  });
});
