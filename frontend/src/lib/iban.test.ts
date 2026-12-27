import { describe, expect, it } from "vitest";

import { bankFromIban, ibanCheckDigitsValid } from "./iban";

/**
 * An IBAN carries two characters whose only job is to catch a typo. Checking them costs nothing
 * and happens on every keystroke; before this, a mistyped IBAN was discovered after submitting,
 * by a failure arriving from somewhere else.
 */
describe("the check digits", () => {
  it("accepts real IBANs, spaced or not", () => {
    // The ECBS test value, and one of this app's own synthetic accounts.
    expect(ibanCheckDigitsValid("NL91ABNA0417164300")).toBe(true);
    expect(ibanCheckDigitsValid("NL91 ABNA 0417 1643 00")).toBe(true);
    expect(ibanCheckDigitsValid("de89370400440532013000")).toBe(true);
  });

  it("catches a single transposed pair, which is the typo it exists for", () => {
    expect(ibanCheckDigitsValid("NL91ABNA0417164003")).toBe(false);
    expect(ibanCheckDigitsValid("NL19ABNA0417164300")).toBe(false);
  });

  it("refuses anything that is not shaped like an IBAN, rather than throwing", () => {
    expect(ibanCheckDigitsValid("")).toBe(false);
    expect(ibanCheckDigitsValid("NL91")).toBe(false);
    expect(ibanCheckDigitsValid("hello world")).toBe(false);
  });
});

describe("the bank behind a Dutch IBAN", () => {
  it("reads the four letters after the check digits", () => {
    expect(bankFromIban("NL91ABNA0417164300")).toBe("ABN AMRO");
    expect(bankFromIban("NL29 INGB 0000 0000 40")).toBe("ING");
  });

  it("says nothing rather than guessing", () => {
    // An unknown code and a foreign IBAN both yield no name — the line then reads "check digits
    // match" without one, which is true. A wrong bank name would be worse than none.
    expect(bankFromIban("NL91ZZZZ0417164300")).toBeNull();
    expect(bankFromIban("DE89370400440532013000")).toBeNull();
    expect(bankFromIban("NL91")).toBeNull();
  });
});
