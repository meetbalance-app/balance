/**
 * THE FORMATTERS WRITE AN AMOUNT ON ITS CURRENCY'S GRID (#1906).
 *
 * `formatEur`'s exact kind capped every currency at two decimals, so a dinar amount lost its last
 * fil ("KWD 1.23" for 1.234), and `formatMoney` forced two on every currency, so a yen amount got
 * cents it does not have ("¥1,200.00"). The grid is the money core's (`minorExponent`), the same
 * ISO 4217 table the backend rounds on. A euro amount is written exactly as before.
 */
import { describe, expect, it } from "vitest";

import { formatEur, formatMoney, printedMinor } from "./utils";

describe("formatEur, exact", () => {
  it("keeps a dinar amount's third decimal", () => {
    expect(formatEur(1.234, "exact", "KWD")).toContain("1.234");
    expect(formatEur(-1234.567, "exact", "KWD")).toContain("1,234.567");
  });

  it("writes a yen amount in whole yen", () => {
    // The symbol is the locale's ("JP¥" outside Japan); the digits are the point.
    expect(formatEur(1200, "exact", "JPY")).toMatch(/¥1,200$/);
    expect(formatEur(1200.4, "exact", "JPY")).toMatch(/¥1,200$/);
  });

  it("writes a euro amount to the cent, as before", () => {
    expect(formatEur(12.5, "exact", "EUR")).toMatch(/€12\.50$/);
  });
});

describe("formatMoney", () => {
  it("writes a yen amount without cents", () => {
    expect(formatMoney(1200, "JPY")).toMatch(/¥1,200$/);
  });

  it("keeps a dinar amount's third decimal", () => {
    expect(formatMoney(1.234, "KWD")).toContain("1.234");
  });

  it("writes a euro amount to the cent, as before", () => {
    expect(formatMoney(12.5, "EUR")).toMatch(/€12\.50$/);
  });
});

describe("printedMinor", () => {
  /* The minor units the formatter PRINTS, which a sum of printed parts adds. `Intl` rounds the
     shortest decimal half away from zero; `toFixed` rounds the binary value, so it read 1.045
     (1.04499… in binary) as 1.04 where the page prints €1.05. */
  it("rounds half a cent the way the page prints it", () => {
    expect(formatEur(1.045, "exact", "EUR")).toMatch(/€1\.05$/);
    expect(printedMinor(1.045, "EUR")).toEqual({ minor: 105, currency: "EUR" });
    expect(printedMinor(-1.045, "EUR")).toEqual({ minor: -105, currency: "EUR" });
  });

  it("counts whole yen and fils", () => {
    expect(printedMinor(1200.5, "JPY")).toEqual({ minor: 1201, currency: "JPY" });
    expect(printedMinor(12.3455, "KWD")).toEqual({ minor: 12346, currency: "KWD" });
  });

  it("refuses a figure past what a number holds exactly", () => {
    expect(printedMinor(1e20, "EUR")).toBeNull();
  });
});
