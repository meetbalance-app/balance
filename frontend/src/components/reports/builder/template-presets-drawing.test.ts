/**
 * The twelve presets say what her drawings say — the numbers in the file, not only what the sheet
 * makes of them (20 September 2026, the inventory's "next block" of 14 September).
 *
 * Four corrections pinned here, each one a value the sheet had been quietly repairing or, in the
 * scatter's case, not repairing at all:
 *  - both scatters put the COUNT on the x axis and the AMOUNT on the logarithmic value axis — her
 *    b6 names them "Aantal transacties →" and "Bedrag in € · logaritmisch"; the other way round
 *    printed the log scale on the count;
 *  - Month comparison's line is a full row (her "Lijn · vol") and its statement compares against
 *    the same month LAST YEAR, which is what the preset's own description promises;
 *  - a table is always a full row (her r.34): the three that said 6 say 12;
 *  - Household cashflow's bar and donut say the halves they are drawn as.
 */
import { describe, expect, it } from "vitest";

import { REPORT_TEMPLATE_PRESETS } from "./template-presets";

const preset = (id: string) => {
  const found = REPORT_TEMPLATE_PRESETS.find((p) => p.id === id);
  if (!found) throw new Error(`no preset ${id}`);
  return found;
};

describe("the presets say what her drawings say", () => {
  it("puts the count across and the amount up the log axis on both scatters", () => {
    for (const id of ["household_cashflow", "counterparties"]) {
      const scatters = preset(id).config.widgets.filter((w) => w.type === "scatter");
      expect(scatters.length, `${id} has one scatter`).toBe(1);
      expect(scatters[0]!.datasource?.metrics).toEqual(["transaction_count", "amount"]);
    }
  });

  it("compares Month comparison against the same month last year, as its description says", () => {
    const statement = preset("month_comparison").config.widgets.find((w) => w.type === "statement");
    expect(statement?.datasource?.filters.compare_to).toBe("previous_year");
    expect(preset("month_comparison").description).toMatch(/last year/);
  });

  it("draws Month comparison's line over a full row", () => {
    const line = preset("month_comparison").config.widgets.find((w) => w.type === "line")!;
    const slot = preset("month_comparison").config.layout.find((s) => s.widgetId === line.id)!;
    expect(slot.w).toBe(12);
  });

  it("declares every table a full row — the number in the file, not only the sheet's repair", () => {
    for (const p of REPORT_TEMPLATE_PRESETS) {
      for (const table of p.config.widgets.filter((w) => w.type === "table")) {
        const slot = p.config.layout.find((s) => s.widgetId === table.id)!;
        expect(slot.w, `${p.id} · ${table.id}`).toBe(12);
      }
    }
  });

  it("declares Household cashflow's bar and donut as the halves they are drawn as", () => {
    const p = preset("household_cashflow");
    const halves = p.config.widgets.filter((w) => w.type === "bar" || w.type === "pie");
    expect(halves.length).toBe(2);
    for (const w of halves) {
      const slot = p.config.layout.find((s) => s.widgetId === w.id)!;
      expect(slot.w, `${w.id}`).toBe(6);
    }
  });
});
