/**
 * HER F13, THE HALF ABOUT THE FACE. The not-measured mark "blijft — (U+2014), in
 * `--c-text-muted`, nooit in de bedragletter en nooit in de inkomsten- of uitgaveninkt".
 *
 * `num` IS the amount face — the serif, the weight, the tracking — and measured on the document as
 * it stood on 13 September the mark carried it in every place it could stand: the statement's
 * amount, share and comparison cells, the KPI headline, a table's unstamped total and every value
 * in a paper ledger. Every assertion here was red against that document. The alignment is a
 * different promise and is asserted to survive: `tabular` and the right edge stay on the cell
 * whatever it prints.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import { NOT_MEASURED } from "@/lib/utils";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { PaperLedger } from "./paper-ledger";
import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === "undefined") {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
});

const CONFIG: ReportTemplateConfig = {
  layout: [
    { widgetId: "tile", x: 0, y: 0, w: 3, h: 2 },
    { widgetId: "pl", x: 0, y: 2, w: 12, h: 4 },
    { widgetId: "rows", x: 0, y: 6, w: 12, h: 4 },
  ],
  widgets: [
    {
      id: "tile",
      type: "kpi",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["month"],
        metrics: ["income"],
        filters: {},
      },
      style: { title: "Income" },
    },
    {
      id: "pl",
      type: "statement",
      datasource: { key: "profit_loss", dimensions: [], metrics: ["amount"], filters: {} },
      style: { title: "Profit and loss", percentOfIncome: true },
    },
    {
      id: "rows",
      type: "table",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "Per category", totalRow: true },
    },
  ],
};

/* NO `question` ON ANY OF THEM, so every mark below is one the document prints on its own: a tile
   summed over a hole is a hole, a statement line with `amount: null` is the planner's own refusal
   and divides into nothing, a previous of zero is a comparison with no division (§26.4), and a
   total row with no stamp prints the mark rather than a sum of the drawn rows. */
const RESOLVED: ReportResolvedWidget[] = [
  {
    widget_id: "tile",
    widget_type: "kpi",
    datasource_key: "cashflow_by_category",
    dataset: [
      { month: "2026-01", income: 100 },
      { month: "2026-02", income: null },
    ],
  },
  {
    widget_id: "pl",
    widget_type: "statement",
    datasource_key: "profit_loss",
    dataset: [
      {
        group: "income",
        kind: "line",
        label: "Salary",
        amount: 3000,
        previous: 2000,
        delta_pct: 50,
        signed: false,
      },
      {
        group: "income",
        kind: "line",
        label: "Abroad",
        amount: null,
        previous: 0,
        delta_pct: null,
        signed: false,
      },
      {
        group: "income",
        kind: "total",
        label: "Total income",
        amount: 3000,
        previous: 2000,
        delta_pct: 50,
        signed: false,
      },
    ],
  },
  {
    widget_id: "rows",
    widget_type: "table",
    datasource_key: "cashflow_by_category",
    dataset: [
      { category: "Groceries", expense: 120 },
      { category: "Abroad", expense: null },
    ],
  },
];

function renderDocument() {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={RESOLVED}
      templateName="Household"
      templateDescription=""
      fromDate="2026-01-01"
      toDate="2026-03-31"
      generatedAt="2026-09-13T10:00:00"
    />,
  );
}

function cell(container: HTMLElement, selector: string): HTMLElement {
  const el = container.querySelector<HTMLElement>(selector);
  if (!el) throw new Error(`nothing rendered at ${selector} — nothing was measured`);
  return el;
}

/** The mark in the muted ink, without the amount face, on a cell that still lines up. */
function expectMark(el: HTMLElement, where: string, { edge = true } = {}) {
  expect(el.textContent?.trim(), where).toBe(NOT_MEASURED);
  expect(el.classList.contains("num"), `${where}: the mark in the amount face`).toBe(false);
  expect(el.classList.contains("text-text-muted"), `${where}: the mark's ink`).toBe(true);
  expect(el.className, `${where}: the alignment stays`).toMatch(/\btabular(?:-nums)?\b/);
  // A cell in a column has a right edge to keep; a headline stands where its block puts it.
  if (edge) expect(el.className, `${where}: the right edge stays`).toContain("text-right");
}

describe("her F13: the not-measured mark is not a figure", () => {
  it("the statement keeps `num` on a figure and takes it off the mark, in all three columns", () => {
    const { container, unmount } = renderDocument();
    for (const column of ["amount", "share", "compare"]) {
      expectMark(
        cell(container, `tr[data-statement-label="Abroad"] td[data-statement-${column}]`),
        column,
      );
      const figure = cell(
        container,
        `tr[data-statement-label="Salary"] td[data-statement-${column}]`,
      );
      expect(figure.textContent?.trim(), column).not.toBe(NOT_MEASURED);
      expect(figure.classList.contains("num"), `${column}: a figure keeps the face`).toBe(true);
    }
    unmount();
  });

  it("the KPI headline and a table's unstamped total print the mark the same way", () => {
    const { container, unmount } = renderDocument();
    expectMark(cell(container, 'article[data-widget-id="tile"] p.text-2xl'), "kpi", {
      edge: false,
    });
    expectMark(
      cell(container, 'article[data-widget-id="rows"] tfoot td[data-numeric="true"]'),
      "total row",
    );
    unmount();
  });

  it("a paper ledger sets the mark without the amount face, on a row and on its total", () => {
    const { container, unmount } = renderWithI18n(
      <PaperLedger
        rows={[
          { key: "rent", label: "Rent", value: "€ 1.000,00" },
          { key: "abroad", label: "Abroad", value: NOT_MEASURED },
        ]}
        total={{ label: "Total", value: NOT_MEASURED }}
      />,
    );
    const values = Array.from(container.querySelectorAll<HTMLElement>("[data-ledger-value]"));
    expect(values.map((el) => el.textContent?.trim())).toEqual([
      "€ 1.000,00",
      NOT_MEASURED,
      NOT_MEASURED,
    ]);
    expect(values[0]!.classList.contains("num"), "a figure keeps the face").toBe(true);
    expectMark(values[1]!, "ledger row");
    expectMark(values[2]!, "ledger total");
    unmount();
  });
});
