/**
 * THE INSTALLATION'S BASE CURRENCY IN THE BROWSER (#1851): a formatter given no currency writes
 * the base `/region` names, and a currency the rates `/system/fx/rates` serves in it lack is named
 * beside the dash. A euro installation is unchanged.
 */
import { afterEach, describe, expect, it } from "vitest";

import { DEFAULT_REGION, getBaseCurrency, setInstallationRegion } from "./installation-region";
import { formatEur, formatMoney, formatWholeCurrency, missingRateCodes } from "./utils";

const AMERICAN = { ...DEFAULT_REGION, country: "US", chosen: true, baseCurrency: "USD" };

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
});

describe("the base currency", () => {
  it("is the euro until the backend names another", () => {
    expect(getBaseCurrency()).toBe("EUR");
    expect(formatEur(12.5)).toContain("€");
  });

  it("is what a formatter writes when it is given no currency", () => {
    setInstallationRegion(AMERICAN);
    expect(getBaseCurrency()).toBe("USD");
    for (const written of [formatEur(1850), formatMoney(1850), formatWholeCurrency(1850)]) {
      expect(written).toContain("$");
      expect(written).not.toContain("€");
    }
    // A currency named outright is still written as itself.
    expect(formatEur(12.5, "exact", "EUR")).toContain("€");
  });

  it("needs no rate for the base, and names any other currency without one", () => {
    setInstallationRegion(AMERICAN);
    const rates = { USD: 1, EUR: 1.25 };
    expect(missingRateCodes(["USD", "EUR", "GBP"], rates)).toEqual(["GBP"]);
  });

  it("reads a region written before the base existed as the euro", () => {
    setInstallationRegion(AMERICAN);
    setInstallationRegion({
      country: "US",
      timeZone: "America/New_York",
      firstWeekday: "sun",
      chosen: true,
    });
    expect(getBaseCurrency()).toBe("EUR");
  });
});
