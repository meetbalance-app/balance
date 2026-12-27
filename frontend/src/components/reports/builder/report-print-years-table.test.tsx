import { describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen } from "@/test/render";
import type { InsightsYears, ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { formatDecimal } from "@/lib/utils";

/**
 * #1668: the years table in the printed report is the Insights page's own table, drawn from the
 * planner's `years` without the page's controls, under the sentence that names the unit. An empty
 * ledger is an empty block, in the block's own words.
 */

vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
}));

const { ReportPrintDocument } = await import("./report-print-document");

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w_years", x: 0, y: 0, w: 12, h: 8 }],
  widgets: [
    {
      id: "w_years",
      type: "years_table",
      datasource: { key: "insights_years", dimensions: [], metrics: [], filters: { lens: "year" } },
      style: { title: "Where the money went" },
    },
  ],
};

const cell = (shown: number, step: -2 | -1 | 0 | 1 | 2 | null = 0) => ({
  exists: true,
  empty: false,
  shown,
  real: shown,
  deviation: step === null ? null : step / 10,
  step,
  running: false,
  partial: false,
});

const YEARS: InsightsYears = {
  base_currency: "EUR",
  lens: "year",
  years: [2024, 2025, 2026],
  full_years: [2024, 2025],
  running_year: 2026,
  through_month: 9,
  partial_year: null,
  partial_from: null,
  columns: [2024, 2025, 2026],
  window: [2024, 2025, 2026],
  shown_year: null,
  nav: { prev: null, next: null },
  colour: true,
  prices: { year: 2026, available: true },
  rows: [
    {
      id: "cat_groceries",
      name: "Groceries",
      family_id: null,
      family_name: null,
      cells: [cell(6480, 1), cell(5900, -1), { ...cell(4100, null), running: true }],
      spark: [],
    },
  ],
  all_rows: [],
  foot: {},
};
YEARS.all_rows = YEARS.rows;

function print(resolved: ReportResolvedWidget[]) {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={resolved}
      templateName="Board pack"
      templateDescription=""
      fromDate="2026-01-01"
      toDate="2026-09-15"
      generatedAt="2026-09-15T10:00:00"
    />,
  );
}

describe("The years table in the printed report (#1668)", () => {
  it("draws the page's table from the planner's answer, under the sentence with the unit", () => {
    const { container } = print([
      {
        widget_id: "w_years",
        widget_type: "years_table",
        datasource_key: "insights_years",
        dataset: [],
        years: YEARS,
      },
    ]);
    const block = container.querySelector("[data-years-table='w_years']");
    expect(block).not.toBeNull();
    expect(block).toHaveTextContent("What you spent each year, in the base currency.");
    expect(block).toHaveTextContent("Groceries");
    expect(block).toHaveTextContent(formatDecimal(6480, 0));
    // A still page: no arrows, no link to every category, no clickable names.
    expect(screen.queryByRole("button", { name: "Earlier years" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Groceries" })).toBeNull();
  });

  it("is an empty block on an empty ledger", () => {
    const { container } = print([
      {
        widget_id: "w_years",
        widget_type: "years_table",
        datasource_key: "insights_years",
        dataset: [],
        empty_reason: "no_rows",
        years: { ...YEARS, rows: [], all_rows: [] },
      },
    ]);
    expect(container.querySelector("[data-years-table='w_years']")).toBeNull();
  });
});
