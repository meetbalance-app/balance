/**
 * A kerncijfer over a statement adds up the LINES — not the lines and the totals the statement
 * wrote under them (#788, rule 41).
 *
 * The server's `_metric_totals` skips a row whose `kind` is "total" and stamps the result on the
 * question. The page adds the rows up itself only for a payload that carries no stamp — an
 * archived run from before the field — and that fallback did not skip them, so an old P&L export
 * headlined income + total income + expenses + total expenses + net result: two and a half times
 * the money it named, on the one surface that leaves the house.
 */
import { beforeAll, describe, expect, it } from "vitest";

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

// The shape `report_planner.py` emits: `_statement_row(group, kind, label, amount, previous)`.
const PROFIT_LOSS = [
  { group: "income", kind: "line", label: "Salary", amount: 3000, previous: 0 },
  { group: "income", kind: "total", label: "Total income", amount: 3000, previous: 0 },
  { group: "expense", kind: "line", label: "Rent", amount: 1200, previous: 0 },
  { group: "expense", kind: "total", label: "Total expenses", amount: 1200, previous: 0 },
  { group: "result", kind: "total", label: "Net result", amount: 1800, previous: 0 },
];

const config: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "kpi",
      datasource: { key: "profit_loss", dimensions: ["label"], metrics: ["amount"], filters: {} },
      style: { title: "Result" },
    },
  ],
};

/* NO `totals` ON THE QUESTION: the archived-run shape, the only one that reaches the page's own
   sum. A stamped payload never did — the server had already left the totals out. */
const resolved = [
  {
    widget_id: "w1",
    widget_type: "kpi",
    datasource_key: "profit_loss",
    dataset: PROFIT_LOSS,
    question: {
      datasource_key: "profit_loss",
      dimensions: ["label"],
      metrics: ["amount"],
      filters: {},
      from_date: "2026-01-01",
      to_date: "2026-01-31",
      scope: null,
    },
  } as unknown as ReportResolvedWidget,
];

describe("a kerncijfer over a statement", () => {
  it("adds up the lines and not the totals the statement wrote under them", () => {
    const view = renderWithI18n(
      <ReportPrintDocument
        config={config}
        resolvedWidgets={resolved}
        templateName="Result"
        templateDescription=""
        fromDate="2026-01-01"
        toDate="2026-01-31"
        generatedAt="2026-01-31T12:00:00Z"
      />,
    );
    const page = document.body.textContent ?? "";
    expect(page, "the two lines: 3.000 + 1.200").toMatch(/4[.,]200/);
    expect(page, "not the lines plus the three totals written under them").not.toMatch(/10[.,]200/);
    view.unmount();
  });
});
