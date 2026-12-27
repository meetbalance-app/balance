/**
 * THE REPORT'S AMOUNTS IN THE INSTALLATION'S BASE, ON ITS GRID (#1906, the #1851 rule).
 *
 * The report's figures are the planner's, computed in the installation's base, and its rounding
 * line adds the parts on the base's grid. The cells, the paper KPI and the statement ledger still
 * named the euro outright (`formatEur(v, "exact", "EUR")`): on a dinar installation a part of
 * 333.333 printed as €333.33, three times under a total of €1,000.00, while the line under the
 * table added 333.333 three times; on a dollar installation every amount carried a euro sign.
 */
import { afterEach, beforeAll, describe, expect, it } from "vitest";

import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
});

function base(code: string) {
  setInstallationRegion({ ...DEFAULT_REGION, chosen: true, baseCurrency: code });
}

function documentOf(type: "table" | "kpi"): ReportTemplateConfig {
  return {
    layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
    widgets: [
      {
        id: "w1",
        type,
        datasource: {
          key: "top_categories_by_spend",
          dimensions: ["category"],
          metrics: ["expense"],
          filters: {},
        },
        style: { title: "Spending" },
      },
    ],
  };
}

function answered(dataset: Record<string, unknown>[]): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "top_categories_by_spend",
      dataset,
      question: {
        datasource_key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
        from_date: "2026-01-01",
        to_date: "2026-01-31",
        scope: null,
      },
    } as unknown as ReportResolvedWidget,
  ];
}

function render(config: ReportTemplateConfig, widgets: ReportResolvedWidget[]) {
  return renderWithI18n(
    <ReportPrintDocument
      config={config}
      resolvedWidgets={widgets}
      templateName="Spending"
      templateDescription=""
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-01-31T12:00:00Z"
    />,
  );
}

/** The amount cells of the widget's own table (the first; the appendix draws it again). */
function cells(): string[] {
  const table = document.querySelector("table");
  return Array.from(table?.querySelectorAll('td[data-numeric="true"]') ?? []).map((td) =>
    (td.textContent ?? "").trim(),
  );
}

const THIRDS = [
  { category: "Rent", expense: 333.333 },
  { category: "Food", expense: 333.333 },
  { category: "Fuel", expense: 333.334 },
];

describe("a report's amounts", () => {
  it("print in dinars, to the fil, on a dinar installation", () => {
    base("KWD");
    const view = render(documentOf("table"), answered(THIRDS));
    const printed = cells();
    expect(printed).toHaveLength(3);
    for (const cell of printed) expect(cell).not.toContain("€");
    expect(printed[0]).toMatch(/333[.,]333/);
    expect(printed[2]).toMatch(/333[.,]334/);
    view.unmount();
  });

  it("print in whole yen on a yen installation", () => {
    base("JPY");
    const view = render(documentOf("table"), answered([{ category: "Rent", expense: 1200 }]));
    const [amount] = cells();
    expect(amount).toContain("¥");
    expect(amount).toMatch(/1[.,]200$/);
    view.unmount();
  });

  it("carry the base's sign, not the euro's, on paper's headline", () => {
    base("KWD");
    const view = render(documentOf("kpi"), answered([{ category: "Rent", expense: 3415.375 }]));
    const headline = Array.from(document.querySelectorAll("p, span")).find((el) =>
      /3[.,]415/.test(el.textContent ?? ""),
    );
    expect(headline?.textContent ?? "").toMatch(/3[.,]415[.,]375/);
    expect(headline?.textContent ?? "").not.toContain("€");
    view.unmount();
  });

  it("keep the euro's two decimals on a euro installation, as before", () => {
    const view = render(documentOf("table"), answered([{ category: "Rent", expense: 17023.6 }]));
    const [amount] = cells();
    expect(amount).toContain("€");
    expect(amount).toMatch(/17[.,]023[.,]60$/);
    view.unmount();
  });
});
