import { describe, expect, it } from "vitest";

import { REPORT_TEMPLATE_PRESETS } from "./template-presets";
import { sizeOf } from "./report-paper";

/**
 * HER `Pagina's` COLUMN — `spec/sjablonen-14.md` — as far as it is an invariant.
 *
 * WHAT WENT WRONG AND WHY NOTHING SAW IT. Measured on 2 September: five of these reports came to
 * exactly 798px of grid rows against a page-1 budget of 797, so five reports her table files as ONE
 * page printed on TWO, the second sheet holding a single block under a running head. The pixel was
 * ours — her sheets put the footer in the bottom margin (`position:absolute; bottom:44px`, eighteen
 * of eighteen) and ours spent 34px of the content band on it. Every pagination test in this suite
 * asserted the FUNCTION's arithmetic against itself; not one asserted a shipped config against her
 * count, so the whole class was invisible.
 *
 * WHY THE FLOOR AND NOT THE EXACT COUNT. Her sheets are composed by hand and packed loosely — her
 * `Kwartaalrapport` page 1 carries two blocks in an 822px band — while the canvas flows blocks and
 * breaks only when one does not fit. So ours legitimately comes to FEWER sheets than hers on the
 * two she spread out (`household_cashflow`, `quarterly_report`), and pinning her exact number would
 * be pinning her hand rather than her rule. The direction that is always a defect is the other one:
 * a report she calls one page that needs two.
 *
 * `spending_pattern` used to be the one that exceeded: its fourth block was a full-width
 * counterparty table she never drew. Her sjablonen-14 of 4 September settled it — the fourth is a
 * KERNCIJFER ("312 tegenpartijen · de grootste twintig dekken 61%") and the sheet is one page —
 * and since 13 September it is.
 */
const ONE_PAGE = [
  "income_statement",
  "counterparties",
  "spending_pattern",
  "budget_vs_actual",
  "fixed_costs",
  "investment_allocation",
  "subscriptions",
];

/** Hers, and ours must not exceed them. */
const HER_CEILING: Record<string, number> = {
  household_cashflow: 3,
  net_worth_year: 2,
  month_comparison: 2,
  quarterly_report: 3,
  wealth_by_year: 2,
};

describe("no template needs more sheets than her table gives it", () => {
  for (const id of ONE_PAGE) {
    it(`${id} is one sheet, as her table says`, () => {
      const preset = REPORT_TEMPLATE_PRESETS.find((entry) => entry.id === id);
      expect(preset, `${id} is not in REPORT_TEMPLATE_PRESETS`).toBeDefined();
      expect(sizeOf(preset!.config).pages).toBe(1);
    });
  }

  for (const [id, ceiling] of Object.entries(HER_CEILING)) {
    it(`${id} is at most ${ceiling} sheet(s)`, () => {
      const preset = REPORT_TEMPLATE_PRESETS.find((entry) => entry.id === id);
      expect(preset, `${id} is not in REPORT_TEMPLATE_PRESETS`).toBeDefined();
      expect(sizeOf(preset!.config).pages).toBeLessThanOrEqual(ceiling);
    });
  }

  it("spending_pattern's fourth block is the counterparties kerncijfer, on the one sheet (her sjablonen-14, sjabloon 4)", () => {
    const preset = REPORT_TEMPLATE_PRESETS.find((entry) => entry.id === "spending_pattern")!;
    const fourth = preset.config.widgets[3]!;
    expect(fourth.type).toBe("custom_kpi");
    expect(fourth.datasource?.key).toBe("top_merchants_by_volume");
    expect(fourth.style?.aggregation).toBe("count");
    // Otherwise the count reads the twenty-five the datasource kept, never the whole ranking.
    expect(fourth.datasource?.filters?.limit).toBe(500);
    const slot = preset.config.layout.find((item) => item.widgetId === fourth.id)!;
    expect(slot.w).toBeLessThanOrEqual(6);
    expect(sizeOf(preset.config).pages).toBe(1);
  });
});
