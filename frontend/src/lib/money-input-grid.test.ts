/**
 * A BALANCE PUT BACK IN ITS FIELD ON ITS CURRENCY'S GRID (#1906).
 *
 * `formatBalanceInput` wrote two decimals whatever the currency. A dinar account holding 1.234
 * opened its balance field on 1.23, and saving the field unchanged stored 1.23: a fil gone without
 * a word. A yen balance opened with cents it does not have.
 */
import { afterEach, describe, expect, it } from "vitest";

import { DEFAULT_REGION, setInstallationRegion } from "./installation-region";
import { formatBalanceInput, parseBalanceInput } from "./money-input";

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
});

describe("formatBalanceInput on the currency's grid", () => {
  it("keeps a dinar balance's fils, and reads back as the same figure", () => {
    const seeded = formatBalanceInput(1.234, "KWD");
    expect(seeded).toBe("1.234");
    expect(parseBalanceInput(seeded)).toBe(1.234);
  });

  it("writes a yen balance in whole yen", () => {
    expect(formatBalanceInput(1200, "JPY")).toBe("1200");
    expect(formatBalanceInput(0, "JPY")).toBe("0");
  });

  it("writes the base's grid when no currency is named", () => {
    setInstallationRegion({ ...DEFAULT_REGION, country: "US", chosen: true, baseCurrency: "JPY" });
    expect(formatBalanceInput(1200)).toBe("1200");
  });

  it("writes a euro balance to the cent, also on zero, as before", () => {
    expect(formatBalanceInput(12.5, "EUR")).toBe("12.50");
    expect(formatBalanceInput(0, "EUR")).toBe("0.00");
  });
});
