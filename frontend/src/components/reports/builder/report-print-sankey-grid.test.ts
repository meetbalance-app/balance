/**
 * THE FLOW'S FIGURES ON THE GRID OF THE REPORT'S CURRENCY (#1906).
 *
 * `buildSankeyData` put every band, legend and endpoint figure on two decimals with `toFixed(2)`:
 * on a yen installation a flow of ¥1,234.6 kept its fraction, which no yen page prints, and on a
 * dinar installation a flow of 12.345 lost its last fil. The report's figures are in the
 * installation's base, so the base's grid is the one they go on.
 */
import { afterEach, describe, expect, it } from "vitest";

import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { buildSankeyData } from "./report-print-document";

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
});

function base(code: string) {
  setInstallationRegion({ ...DEFAULT_REGION, chosen: true, baseCurrency: code });
}

const ROWS = (value: number) => [{ source: "Salary", target: "Groceries", amount: value }];

function figures(value: number) {
  const data = buildSankeyData(ROWS(value), "source", "target", "amount");
  return [
    data.links[0]?.value,
    data.sourceLegend[0]?.value,
    data.targetLegend[0]?.value,
    data.sourceWhole[0]?.value,
    data.targetWhole[0]?.value,
  ];
}

describe("the flow's figures", () => {
  it("are whole yen on a yen installation", () => {
    base("JPY");
    expect(figures(1234.6)).toEqual([1235, 1235, 1235, 1235, 1235]);
  });

  it("keep the fil on a dinar installation", () => {
    base("KWD");
    expect(figures(12.345)).toEqual([12.345, 12.345, 12.345, 12.345, 12.345]);
  });

  it("are to the cent on a euro installation, as before", () => {
    expect(figures(12.345678)).toEqual([12.35, 12.35, 12.35, 12.35, 12.35]);
  });
});
