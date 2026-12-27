/**
 * `1250,50` and `1250.50` are the same amount (#574).
 *
 * That sentence is the whole acceptance. Fourteen fields were `<input type="number">`, which lets
 * the browser decide what a valid number is — a POINT, everywhere — so a reader typing a comma saw
 * it in the box and the handler received an empty string. Dutch and German both type commas and
 * both are launch markets.
 *
 * THE ASSERTION THAT CARRIES IT is not the comma; it is `1250.50` under a Dutch locale. Reading the
 * separator from the LANGUAGE rather than from the number is the obvious repair and it is worse
 * than the bug: it turns a point-typing Dutch reader's 1250.50 into 125050, a silent hundred-fold
 * error on a money path. So the language is consulted only for the one shape the digits cannot
 * settle.
 */
import { afterEach, describe, expect, it } from "vitest";

import { getActiveBcp47, setActiveLocale } from "./i18n/runtime";
import { formatNumberInput, localeDecimalSeparator, parseMoney } from "./money-input";

describe("the amount a reader meant", () => {
  it.each(["nl", "de", "en", "fr"])("reads 1250,50 and 1250.50 the same in %s", (locale) => {
    // THE ACCEPTANCE SENTENCE. Both spellings, every launch language, one amount.
    expect(parseMoney("1250,50", locale)).toBe(1250.5);
    expect(parseMoney("1250.50", locale)).toBe(1250.5);
  });

  it("reads a grouped amount whichever way it is grouped", () => {
    // The last separator divides, in every convention there is.
    expect(parseMoney("1.250,50", "nl")).toBe(1250.5);
    expect(parseMoney("1,250.50", "en")).toBe(1250.5);
    // And crossing them over still works, because the rule reads the number and not the language.
    expect(parseMoney("1.250,50", "en")).toBe(1250.5);
    expect(parseMoney("1,250.50", "nl")).toBe(1250.5);
  });

  it("reads a repeated separator as grouping, never as a fraction", () => {
    expect(parseMoney("1.250.000", "nl")).toBe(1250000);
    expect(parseMoney("1,250,000", "en")).toBe(1250000);
  });

  it("asks the language only for the one shape the digits cannot settle", () => {
    // `1.250` is 1250 to a Dutch reader and 1.25 to an English one. Nothing in the string decides
    // it, so this is the single case where the locale gets a vote — and it is the last resort.
    expect(parseMoney("1.250", "nl")).toBe(1250);
    expect(parseMoney("1.250", "en")).toBe(1.25);
    expect(parseMoney("1,250", "en")).toBe(1250);
    expect(parseMoney("1,250", "nl")).toBe(1.25);
  });

  it("keeps a half-typed amount readable", () => {
    // Somebody in the middle of typing has a trailing separator. That is not an error and it is not
    // zero — it is 1250 so far.
    expect(parseMoney("1250,", "nl")).toBe(1250);
    expect(parseMoney("1250.", "en")).toBe(1250);
  });

  it("ignores what is not part of the number", () => {
    expect(parseMoney("€ 1.250,50", "nl")).toBe(1250.5);
    expect(parseMoney("1 250,50", "nl")).toBe(1250.5);
    // A non-breaking space and a thin space, which is what a formatted figure carries when it is
    // pasted back in.
    expect(parseMoney("1 250,50", "nl")).toBe(1250.5);
    expect(parseMoney("1 250,50", "nl")).toBe(1250.5);
  });

  it("keeps a minus", () => {
    expect(parseMoney("-12,50", "nl")).toBe(-12.5);
    expect(parseMoney("-12.50", "en")).toBe(-12.5);
    // The typographic minus the app itself prints, pasted back in.
    expect(parseMoney("\u221212,50", "nl")).toBe(-12.5);
  });

  it("answers null for nothing, never zero", () => {
    // A field that turns an unreadable string into 0 is how a holding came to count as €0 in net
    // worth (#565). Null is "no figure"; the caller decides what to do with nothing.
    expect(parseMoney("", "nl")).toBeNull();
    expect(parseMoney("   ", "nl")).toBeNull();
    expect(parseMoney("abc", "nl")).toBeNull();
    expect(parseMoney("€", "nl")).toBeNull();
    expect(parseMoney(",", "nl")).toBeNull();
  });

  it("refuses any letter instead of dropping it", () => {
    // The owner, 24 September 2026: a letter is an error, not noise. Dropping it read her own
    // example as 5000 and "1O0" as 10 — a typo saved as a different amount.
    expect(parseMoney("5.000,0O", "nl")).toBeNull();
    expect(parseMoney("1O0", "nl")).toBeNull();
    expect(parseMoney("12abc", "en")).toBeNull();
    expect(parseMoney("EUR 12", "en")).toBeNull();
    expect(parseMoney("€ 12", "en")).toBe(12);
  });

  it("reads more than two decimals as given", () => {
    // A rate or a unit price is not a rounding error to be swallowed.
    expect(parseMoney("1.2345", "en")).toBe(1.2345);
    expect(parseMoney("1,2345", "nl")).toBe(1.2345);
  });

  it("reads brackets as a minus, as every importer does (#1576)", () => {
    // An accountant's (12,50) is minus 12,50; as noise the brackets left it plus.
    expect(parseMoney("(12,50)", "nl")).toBe(-12.5);
    expect(parseMoney("€ (1.250,00)", "nl")).toBe(-1250);
    // A bracket anywhere else is a typo, refused like a letter.
    expect(parseMoney("(12,50", "nl")).toBeNull();
    expect(parseMoney("12,50)", "nl")).toBeNull();
  });

  it("refuses a repeated separator that does not group in threes (#1576)", () => {
    // "12,5,0" is a typo; read as grouping it was saved as 1250.
    expect(parseMoney("12,5,0", "nl")).toBeNull();
    expect(parseMoney("1.25.000", "nl")).toBeNull();
    expect(parseMoney("-1.250.000", "nl")).toBe(-1250000);
  });

  it("keeps a minus typed as an en dash (#1576)", () => {
    // A word processor makes one of a typed minus (U+2013), and as noise it made the figure
    // positive. Escaped, as the U+2212 case is: in review it looks like a hyphen.
    expect(parseMoney("–5", "nl")).toBe(-5);
    expect(parseMoney("–12,50", "nl")).toBe(-12.5);
  });

  it("knows what each language separates with", () => {
    expect(localeDecimalSeparator("nl")).toBe(",");
    expect(localeDecimalSeparator("de")).toBe(",");
    expect(localeDecimalSeparator("en")).toBe(".");
    // An unknown tag must not throw — it falls back to the point rather than taking the page down.
    expect(localeDecimalSeparator("zz-ZZ")).toBe(".");
  });
});

describe("a stored figure put back in a field (#1576)", () => {
  afterEach(() => setActiveLocale("en"));

  it.each(["nl", "de", "en", "fr"] as const)("reads back as itself in %s", (locale) => {
    // THE ACCEPTANCE: a quantity of 1,234 is still 1,234 after a save in Dutch. `String(n)` wrote
    // "1.234", which Dutch reads as a thousand.
    setActiveLocale(locale);
    for (const figure of [1.234, -12.345, 12500.125, 1234.5, 1250, 0.5]) {
      expect(parseMoney(formatNumberInput(figure), getActiveBcp47())).toBe(figure);
    }
  });

  it("writes the decimal the language reads, and nothing for nothing stored", () => {
    setActiveLocale("nl");
    expect(formatNumberInput(1.234)).toBe("1,234");
    expect(formatNumberInput(null)).toBe("");
    setActiveLocale("en");
    expect(formatNumberInput(1.234)).toBe("1.234");
  });
});
