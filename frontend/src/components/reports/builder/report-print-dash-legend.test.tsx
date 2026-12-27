/**
 * THE MAILED DOCUMENT'S HALF OF THE PAPER BUNDLE — her F13 line under a block on the route that
 * has no sheets, #665's statement as a table with a head the browser can repeat, and the two cells
 * that printed a hyphen where her mark goes.
 *
 * Every assertion here was red against the document as it stood before the patch: the line did
 * not exist on this route, the statement was a stack of divs, and a hole in a table printed "-".
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import { NOT_MEASURED } from "@/lib/utils";
import type { ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";
import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";

import { blockPrintsNotMeasured } from "./block-footnotes";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { from_date: "2026-01-01", to_date: "2026-03-31" };

const WIDGETS: ReportTemplateWidget[] = [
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
    style: { title: "Profit and loss" },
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
  {
    id: "bars",
    type: "bar",
    datasource: {
      key: "cashflow_by_category",
      dimensions: ["month"],
      metrics: ["net"],
      filters: {},
    },
    style: { title: "Net per month" },
  },
];

const CONFIG: ReportTemplateConfig = {
  layout: WIDGETS.map((w, index) => ({ widgetId: w.id, x: 0, y: index * 4, w: 12, h: 4 })),
  widgets: WIDGETS,
};

function question(widget: ReportTemplateWidget, totals?: Record<string, number>) {
  return {
    datasource_key: widget.datasource!.key,
    dimensions: widget.datasource!.dimensions ?? [],
    metrics: widget.datasource!.metrics ?? [],
    filters: widget.datasource!.filters ?? {},
    ...PERIOD,
    ...(totals ? { totals } : {}),
  };
}

const PAYLOAD: RenderTemplatePayload = {
  config: CONFIG,
  resolved_widgets: [
    {
      widget_id: "tile",
      widget_type: "kpi",
      datasource_key: "cashflow_by_category",
      dataset: [
        { month: "2026-01", income: 100 },
        { month: "2026-02", income: null },
      ],
      question: question(WIDGETS[0]!) as never,
    },
    {
      widget_id: "pl",
      widget_type: "statement",
      datasource_key: "profit_loss",
      dataset: [
        { group: "income", kind: "line", label: "Salary", amount: 3000, signed: false },
        { group: "income", kind: "line", label: "Abroad", amount: null, signed: false },
        { group: "income", kind: "total", label: "Total income", amount: 3000, signed: false },
        { group: "result", kind: "total", label: "Net result", amount: 3000, signed: true },
      ],
      question: question(WIDGETS[1]!) as never,
    },
    {
      widget_id: "rows",
      widget_type: "table",
      datasource_key: "cashflow_by_category",
      dataset: [
        { category: "Groceries", expense: 120 },
        { category: "Abroad", expense: null },
      ],
      total_rows: 5,
      question: question(WIDGETS[2]!, {}) as never,
    },
    {
      widget_id: "bars",
      widget_type: "bar",
      datasource_key: "cashflow_by_category",
      dataset: [
        { month: "2026-01", net: 40 },
        { month: "2026-02", net: 50 },
      ],
      question: question(WIDGETS[3]!, { net: 90 }) as never,
    },
  ],
  template_name: "Household report",
  template_description: "",
  from_date: PERIOD.from_date,
  to_date: PERIOD.to_date,
  generated_at: "2026-09-13T10:00:00",
  locale: "en",
  fx_estimate_currencies: [],
};

function article(id: string): HTMLElement {
  const node = document.querySelector<HTMLElement>(`article[data-widget-id="${id}"]`);
  if (!node) throw new Error(`no article for ${id} — nothing was measured`);
  return node;
}

describe("the mailed document carries her F13 line under exactly the blocks that print the mark", () => {
  it("one line per such block, none under the others, and the helper is the judge", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={PAYLOAD} />);
    const period = { fromDate: PERIOD.from_date, toDate: PERIOD.to_date };
    let drawn = 0;
    for (const widget of WIDGETS) {
      const resolved = PAYLOAD.resolved_widgets.find((r) => r.widget_id === widget.id)!;
      const lines = article(widget.id).querySelectorAll("[data-dash-legend]").length;
      expect(lines, `${widget.id} (${widget.type})`).toBe(
        blockPrintsNotMeasured(widget, resolved, period) ? 1 : 0,
      );
      drawn += lines;
    }
    // Three of the four print a mark: the tile's sum has a hole, the statement a line without an
    // amount, the table a hole and a total row without a stamp. The bar's caption is stamped.
    expect(drawn).toBe(3);
    expect(article("bars").querySelector("[data-dash-legend]")).toBeNull();
    const line = article("tile").querySelector("[data-dash-legend]")!;
    expect(line.textContent).toContain(NOT_MEASURED);
    expect(line.textContent).toMatch(/0[,.]00/);
    view.unmount();
  });
});

describe("#665: the statement is a table", () => {
  it("has a thead the browser can repeat, and its rows keep the attributes the other gates read", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={PAYLOAD} />);
    const block = article("pl");
    const heads = block.querySelectorAll("table > thead > tr > th");
    expect(heads.length, "Line · This period; no comparison, no share").toBe(2);
    const rows = block.querySelectorAll("table > tbody > tr[data-statement-group]");
    expect(rows.length).toBe(4);
    const abroad = block.querySelector('tr[data-statement-label="Abroad"]')!;
    expect(abroad.querySelector("td[data-statement-amount]")?.textContent?.trim()).toBe(
      NOT_MEASURED,
    );
    const result = block.querySelector('tr[data-statement-group="result"]')!;
    expect(result.className).toContain("text-sm");
    // The shell and the scroller carry the classes the print stylesheet frees for fragmentation.
    expect(block.querySelector(".report-print-statement")).not.toBeNull();
    expect(block.querySelector(".report-print-statement-scroll table")).not.toBeNull();
    view.unmount();
  });
});

describe("a hole prints her mark, not a hyphen", () => {
  it("in the table's cell, and the remainder line lines its digits up", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={PAYLOAD} />);
    const block = article("rows");
    const cells = Array.from(block.querySelectorAll('tbody td[data-numeric="true"]')).map((td) =>
      td.textContent?.trim(),
    );
    expect(cells).toContain(NOT_MEASURED);
    expect(cells).not.toContain("-");
    const remainder = block.querySelector("[data-rows-omitted]")!;
    expect(remainder.getAttribute("data-rows-omitted")).toBe("3");
    expect(remainder.className).toContain("tabular-nums");
    // The appendix's scroller is on the no-cards list now (#737 K13).
    expect(document.querySelector(".report-print-appendix-table")).not.toBeNull();
    view.unmount();
  });
});
