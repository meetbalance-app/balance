/**
 * The base-currency gate on the strings that made it necessary (#1928): English that says "the base
 * currency" over a translation that still says the euro, in the forms each language writes it, and
 * the continent that begins like it. `--null` is held on a copy, never on the real files.
 */
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterEach, describe, expect, it } from "vitest";

import { findingsOver, namesTheEuro, run } from "./check-i18n-base-currency.mjs";

describe("namesTheEuro", () => {
  it("reads the sign, the code and each language's word, inflected and compounded", () => {
    const named = [
      ["en", "converted to euros"],
      ["nl", "Geen eurokoers — dit cijfer kan niet worden omgerekend"],
      ["nl", "Een doel is meer dan € 0."],
      ["de", "Wert (EUR)"],
      ["pl", "Co wydałeś każdego roku, w eurach."],
      ["fi", "15 000 euron laina on −15 000."],
      ["cs", "převedeno na eura"],
      ["lt", "perskaičiuota į eurus"],
      ["hu", "euróban"],
      ["sl", "pretvorjeno v evre"],
      ["lv", "pārrēķināts eiro"],
      ["bg", "превърнати в евро"],
      ["el", "μετατρεπόμενα σε ευρώ"],
    ];
    for (const [locale, text] of named)
      expect(namesTheEuro(text, locale), `${locale}: ${text}`).toBe(true);
  });

  it("does not read Europe, a Greek word that begins like the euro, or the base currency", () => {
    const not = [
      ["en", "Bank sync in Europe, the UK, the US and Canada"],
      ["en", "converted to the base currency"],
      ["sk", "v Európe, Spojenom kráľovstve"],
      ["hu", "Európában, az Egyesült Királyságban"],
      ["fi", "Euroopassa"],
      ["sl", "v Evropi"],
      ["lv", "Eiropā"],
      ["bg", "в Европа"],
      ["el", "Οικονομική ευρωστία"],
      ["el", "στην Ευρώπη"],
      ["nl", "omgerekend naar de basisvaluta"],
    ];
    for (const [locale, text] of not)
      expect(namesTheEuro(text, locale), `${locale}: ${text}`).toBe(false);
  });
});

describe("findingsOver", () => {
  it("names a translation that keeps the euro the English dropped, and nothing else", () => {
    const en = {
      figures: { step: { fxRateMissing: "No exchange rate", priceNote: "Prices in € and $" } },
      about: { tagline: "Bank sync in Europe" },
    };
    const findings = findingsOver(en, {
      de: {
        figures: { step: { fxRateMissing: "Kein Euro-Kurs", priceNote: "Preise in € und $" } },
        about: { tagline: "Banksync in Europa" },
      },
      nl: {
        figures: { step: { fxRateMissing: "Geen wisselkoers", priceNote: "Prijzen in € en $" } },
        about: { tagline: "Banksync in Europa" },
      },
    });
    expect(findings).toEqual([
      { locale: "de", key: "figures.step.fxRateMissing", text: "Kein Euro-Kurs" },
    ]);
  });
});

describe("the CLI", () => {
  const made = [];
  afterEach(() => {
    for (const dir of made.splice(0)) rmSync(dir, { recursive: true, force: true });
  });

  function messages(files) {
    const dir = mkdtempSync(join(tmpdir(), "i18n-base-currency-"));
    made.push(dir);
    for (const [locale, body] of Object.entries(files)) {
      writeFileSync(join(dir, `${locale}.json`), JSON.stringify(body, null, 2) + "\n");
    }
    return dir;
  }

  const EN = { budgetSettings: { intro: "Monthly amount, in the base currency." } };
  const STALE = {
    en: EN,
    nl: { budgetSettings: { intro: "Maandelijks bedrag (EUR)." } },
    de: { budgetSettings: { intro: "Monatsbetrag (EUR)." } },
  };

  it("is red, naming the key and the languages, and green once each says what the English says", () => {
    const out = [];
    expect(
      run(
        [`--dir=${messages(STALE)}`],
        (l) => out.push(l),
        (l) => out.push(l),
      ),
    ).toBe(1);
    expect(out.join("\n")).toContain("budgetSettings.intro  (2: de nl)");

    const fixed = messages({
      en: EN,
      nl: { budgetSettings: { intro: "Maandelijks bedrag, in de basisvaluta." } },
      de: { budgetSettings: { intro: "Monatsbetrag, in der Basiswährung." } },
    });
    expect(
      run(
        [`--dir=${fixed}`],
        () => {},
        () => {},
      ),
    ).toBe(0);
  });

  it("--null clears the machine-filled value for the refill and leaves Dutch to a person", () => {
    const at = messages(STALE);
    const out = [];
    expect(
      run(
        [`--dir=${at}`, "--null"],
        (l) => out.push(l),
        () => {},
      ),
    ).toBe(0);
    const read = (locale) => JSON.parse(readFileSync(join(at, `${locale}.json`), "utf8"));
    expect(read("de").budgetSettings.intro).toBeNull();
    expect(read("nl").budgetSettings.intro).toBe("Maandelijks bedrag (EUR).");
    expect(out.join("\n")).toContain("nl by hand: budgetSettings.intro");
    // A null names nothing: the machine-filled language passes until the translator refills it.
    const after = [];
    run(
      [`--dir=${at}`],
      () => {},
      (l) => after.push(l),
    );
    expect(after.join("\n")).toContain("budgetSettings.intro  (1: nl)");
  });
});
