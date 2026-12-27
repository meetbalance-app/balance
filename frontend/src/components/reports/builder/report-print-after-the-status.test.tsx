/**
 * THE GUARDED HALF OF THE BLOCK AFTER THE STATUS OF 14 SEPTEMBER — four things the print document
 * owes and the status readers found missing, each held here: the appendix leaves the category id
 * out (a column nobody asked for, since the planner puts the id on every category row); a
 * kerncijfer with the not-measured mark carries its reason (her F13, D3 — reported built on
 * 13 September when it was not); the donut legend's mark takes the muted ink (F13, D2-rest); the
 * spreiding names its axes with the unit, goes logarithmic, and says what a point is (her §12
 * and b6, D5-rest).
 *
 * These stood as expected-fail while `APPLY-blok-rest.py` had not landed — the print document is a
 * guarded file, the maintainer applies it — and were flipped the moment it did (14 September).
 */
import { beforeAll, describe, expect, it } from "vitest";

import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { renderWithI18n } from "@/test/render";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

function render(config: ReportTemplateConfig, resolvedWidgets: ReportResolvedWidget[]) {
  renderWithI18n(
    <ReportPrintDocument
      config={config}
      resolvedWidgets={resolvedWidgets}
      templateName="Household report"
      templateDescription=""
      fromDate="2026-09-01"
      toDate="2026-09-13"
      generatedAt="2026-09-13T21:00:00"
    />,
  );
}

const QUESTION = {
  filters: {},
  from_date: "2026-09-01",
  to_date: "2026-09-13",
};

describe("the appendix, once the category id rides with the name", () => {
  it("prints no column for the id", () => {
    render(
      {
        layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 4 }],
        widgets: [
          {
            id: "w1",
            type: "table",
            datasource: {
              key: "top_categories_by_spend",
              dimensions: ["category"],
              metrics: ["expense"],
            },
            style: { title: "Per category" },
          },
        ],
      } as unknown as ReportTemplateConfig,
      [
        {
          widget_id: "w1",
          widget_type: "table",
          datasource_key: "top_categories_by_spend",
          question: {
            ...QUESTION,
            datasource_key: "top_categories_by_spend",
            dimensions: ["category"],
            metrics: ["expense"],
          },
          dataset: [
            { category: "Groceries", category_id: "cat_groceries", expense: 54.5 },
            { category: "Transport", category_id: "cat_transport", expense: 12 },
          ],
          total_rows: 2,
        },
      ] as unknown as ReportResolvedWidget[],
    );
    const heads = Array.from(document.querySelectorAll(".report-print-appendix-table th"), (th) =>
      th.textContent?.trim(),
    );
    expect(heads.length).toBeGreaterThan(0);
    expect(heads.join(" ")).not.toMatch(/category.?id/i);
  });
});

describe("a kerncijfer with the not-measured mark carries its reason (F13, D3)", () => {
  it("counts the rows it could not sum, under the mark", () => {
    render(
      {
        layout: [{ widgetId: "k1", x: 0, y: 0, w: 3, h: 2 }],
        widgets: [
          {
            id: "k1",
            type: "kpi",
            datasource: {
              key: "cashflow_by_category",
              dimensions: ["category"],
              metrics: ["expense"],
            },
            style: { title: "Spend" },
          },
        ],
      } as unknown as ReportTemplateConfig,
      [
        {
          widget_id: "k1",
          widget_type: "kpi",
          datasource_key: "cashflow_by_category",
          question: {
            ...QUESTION,
            datasource_key: "cashflow_by_category",
            dimensions: ["category"],
            metrics: ["expense"],
            totals: { expense: null },
          },
          dataset: [
            { category: "Groceries", expense: 54.5 },
            { category: "Abroad", expense: null },
            { category: "Also abroad", expense: null },
          ],
          total_rows: 3,
        },
      ] as unknown as ReportResolvedWidget[],
    );
    const reason = document.querySelector("[data-kpi-reason]");
    expect(reason, "the reason line under the mark").not.toBeNull();
    expect(reason?.textContent?.trim()).toBe("2 rows could not be summed");
  });
});

describe("the donut legend's mark (F13, D2-rest)", () => {
  it("stands in the muted ink and not in the figure face", () => {
    render(
      {
        layout: [{ widgetId: "p1", x: 0, y: 0, w: 6, h: 4 }],
        widgets: [
          {
            id: "p1",
            type: "pie",
            datasource: {
              key: "top_categories_by_spend",
              dimensions: ["category"],
              metrics: ["expense"],
            },
            style: { title: "Per category", legendValue: "amount" },
          },
        ],
      } as unknown as ReportTemplateConfig,
      [
        {
          widget_id: "p1",
          widget_type: "pie",
          datasource_key: "top_categories_by_spend",
          question: {
            ...QUESTION,
            datasource_key: "top_categories_by_spend",
            dimensions: ["category"],
            metrics: ["expense"],
          },
          dataset: [
            { category: "Groceries", category_id: "cat_groceries", expense: 54.5 },
            { category: "Abroad", category_id: "cat_abroad", expense: null },
          ],
          total_rows: 2,
        },
      ] as unknown as ReportResolvedWidget[],
    );
    const marks = Array.from(document.querySelectorAll("[data-legend-value]")).filter(
      (el) => el.textContent?.trim() === "—",
    );
    expect(marks.length, "one legend entry prints the mark").toBeGreaterThan(0);
    for (const mark of marks) {
      expect(mark.className).not.toMatch(/\bnum\b/);
      expect(mark.className).toMatch(/text-text-muted/);
    }
  });
});

describe("the spreiding names its axes and goes logarithmic (§12, b6, D5-rest)", () => {
  const CONFIG = {
    layout: [{ widgetId: "s1", x: 0, y: 0, w: 6, h: 4 }],
    widgets: [
      {
        id: "s1",
        type: "scatter",
        datasource: {
          key: "top_merchants_by_volume",
          dimensions: ["merchant"],
          metrics: ["transaction_count", "amount"],
        },
        style: { title: "Spread" },
      },
    ],
  } as unknown as ReportTemplateConfig;
  const answer = (rows: Array<Record<string, unknown>>) =>
    [
      {
        widget_id: "s1",
        widget_type: "scatter",
        datasource_key: "top_merchants_by_volume",
        question: {
          ...QUESTION,
          datasource_key: "top_merchants_by_volume",
          dimensions: ["merchant"],
          metrics: ["transaction_count", "amount"],
        },
        dataset: rows,
        total_rows: rows.length,
      },
    ] as unknown as ReportResolvedWidget[];

  it("names both axes with the unit, says the value axis is logarithmic, and captions the points", () => {
    render(
      CONFIG,
      answer([
        { merchant: "Albert Heijn", transaction_count: 12, amount: 540.25 },
        { merchant: "Jumbo", transaction_count: 3, amount: 61 },
        { merchant: "Netflix", transaction_count: 1, amount: 17.99 },
      ]),
    );
    const y = document.querySelector('[data-scatter-axis="y"]');
    const x = document.querySelector('[data-scatter-axis="x"]');
    expect(y?.textContent?.trim()).toBe("Amount in € · logarithmic");
    expect(x?.textContent?.trim()).toBe("Transactions →");
    expect(document.querySelector("[data-scatter-caption]")?.textContent?.trim()).toBe(
      "3 points · one per merchant",
    );
  });

  it("names the base's sign on a dollar installation (#1850)", () => {
    setInstallationRegion({
      country: "US",
      timeZone: "America/New_York",
      firstWeekday: "sun",
      chosen: true,
      baseCurrency: "USD",
    });
    try {
      render(
        CONFIG,
        answer([
          { merchant: "Albert Heijn", transaction_count: 12, amount: 540.25 },
          { merchant: "Refund", transaction_count: 1, amount: 0 },
        ]),
      );
      const y = document.querySelector('[data-scatter-axis="y"]');
      expect(y?.textContent?.trim()).toBe("Amount in $");
    } finally {
      setInstallationRegion({ ...DEFAULT_REGION });
    }
  });

  it("stays linear, and says nothing about a log, when a point sits at or under zero", () => {
    render(
      CONFIG,
      answer([
        { merchant: "Albert Heijn", transaction_count: 12, amount: 540.25 },
        { merchant: "Refund", transaction_count: 1, amount: 0 },
      ]),
    );
    const y = document.querySelector('[data-scatter-axis="y"]');
    expect(y?.textContent?.trim()).toBe("Amount in €");
  });

  // A withheld amount (no rate) arrives as null: it is no point, not a point at zero (#1719).
  it("draws no point for a withheld value, and keeps the logarithmic axis", () => {
    render(
      CONFIG,
      answer([
        { merchant: "Albert Heijn", transaction_count: 12, amount: 540.25 },
        { merchant: "Jumbo", transaction_count: 3, amount: 61 },
        { merchant: "Abroad", transaction_count: 2, amount: null },
      ]),
    );
    expect(document.querySelector("[data-scatter-caption]")?.textContent?.trim()).toBe(
      "2 points · one per merchant",
    );
    const y = document.querySelector('[data-scatter-axis="y"]');
    expect(y?.textContent?.trim()).toBe("Amount in € · logarithmic");
  });
});

/* WHAT THE SECOND READERS FOUND IN THE GUARDED HALF, 14 September — held as expected-fail while
   the second apply script had not landed, flipped to plain cases the moment it did. */
describe("the reason comes from the planner (F13, D3 — the second readers)", () => {
  const CONFIG = (type: string, style: Record<string, unknown>) =>
    ({
      layout: [{ widgetId: "k2", x: 0, y: 0, w: 3, h: 2 }],
      widgets: [
        {
          id: "k2",
          type,
          datasource: {
            key: "cashflow_by_category",
            dimensions: ["category"],
            metrics: ["expense"],
          },
          style,
        },
      ],
    }) as unknown as ReportTemplateConfig;
  const answer = (
    type: string,
    rows: Array<Record<string, unknown>>,
    question: Record<string, unknown>,
  ) =>
    [
      {
        widget_id: "k2",
        widget_type: type,
        datasource_key: "cashflow_by_category",
        question: {
          ...QUESTION,
          datasource_key: "cashflow_by_category",
          dimensions: ["category"],
          metrics: ["expense"],
          ...question,
        },
        dataset: rows,
        total_rows: 25,
      },
    ] as unknown as ReportResolvedWidget[];

  it("prints the mark and the planner's count when the whole had holes the drawn rows do not", () => {
    // The mailed route holds the rows AFTER the limit — here one row, no hole — while the
    // planner measured the whole: no total for `expense`, three rows refused.
    render(
      CONFIG("kpi", { title: "Spend" }),
      answer("kpi", [{ category: "Groceries", expense: 54.5 }], {
        totals: {},
        unsummed: { expense: 3 },
      }),
    );
    const reason = document.querySelector("[data-kpi-reason]");
    expect(reason, "the mark, not the sum of a slice").not.toBeNull();
    expect(reason?.textContent?.trim()).toBe("3 rows could not be summed");
  });

  it("the custom kerncijfer carries the reason too, with its mark out of the figure face", () => {
    render(
      CONFIG("custom_kpi", { title: "Spend", aggregation: "sum", format: "currency" }),
      answer(
        "custom_kpi",
        [
          { category: "Groceries", expense: 54.5 },
          { category: "Abroad", expense: null },
        ],
        { totals: {}, unsummed: { expense: 1 } },
      ),
    );
    const reason = document.querySelector("[data-kpi-reason]");
    expect(reason?.textContent?.trim()).toBe("1 row could not be summed");
    const figure = reason?.previousElementSibling;
    expect(figure?.textContent?.trim()).toBe("—");
    expect(figure?.className, "F13: the mark is never in the figure face").not.toMatch(/\bnum\b/);
  });
});

describe("the spreiding's x-axis carries its unit (D5-rest — the second readers)", () => {
  it("names a money x-axis in euro, through the same rule as the y-axis", () => {
    render(
      {
        layout: [{ widgetId: "s2", x: 0, y: 0, w: 6, h: 4 }],
        widgets: [
          {
            id: "s2",
            type: "scatter",
            datasource: {
              key: "top_merchants_by_volume",
              dimensions: ["merchant"],
              metrics: ["amount", "transaction_count"],
            },
            style: { title: "Spread" },
          },
        ],
      } as unknown as ReportTemplateConfig,
      [
        {
          widget_id: "s2",
          widget_type: "scatter",
          datasource_key: "top_merchants_by_volume",
          question: {
            ...QUESTION,
            datasource_key: "top_merchants_by_volume",
            dimensions: ["merchant"],
            metrics: ["amount", "transaction_count"],
          },
          dataset: [
            { merchant: "Albert Heijn", transaction_count: 12, amount: 540.25 },
            { merchant: "Jumbo", transaction_count: 3, amount: 61 },
          ],
          total_rows: 2,
        },
      ] as unknown as ReportResolvedWidget[],
    );
    expect(document.querySelector('[data-scatter-axis="x"]')?.textContent?.trim()).toBe(
      "Amount in € →",
    );
  });
});
