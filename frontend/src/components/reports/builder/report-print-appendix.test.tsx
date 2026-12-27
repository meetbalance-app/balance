/**
 * THE MAILED DOCUMENT'S DATA APPENDIX — the readers' finding D7, in four parts.
 *
 * Every assertion here was red against the document as it stood: the appendix printed the mark
 * with no F13 line under it, stamped `Generated: 2026-09-13T10:00:00` as the backend's ISO string,
 * named a block's source by humanising its key (`Cashflow By Category`), and printed the stored
 * category name beside a pie that had translated it.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import { formatDateTime, NOT_MEASURED } from "@/lib/utils";
import type { ReportTemplateWidget } from "@/lib/types";
import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { from_date: "2026-01-01", to_date: "2026-03-31" };
const GENERATED = "2026-09-13T10:00:00";

const TABLE: ReportTemplateWidget = {
  id: "rows",
  type: "table",
  datasource: {
    key: "cashflow_by_category",
    dimensions: ["category"],
    metrics: ["expense"],
    filters: {},
  },
  style: { title: "Per category" },
};

function payload(rows: Array<Record<string, unknown>>): RenderTemplatePayload {
  return {
    config: { layout: [{ widgetId: "rows", x: 0, y: 0, w: 12, h: 4 }], widgets: [TABLE] },
    resolved_widgets: [
      {
        widget_id: "rows",
        widget_type: "table",
        datasource_key: "cashflow_by_category",
        dataset: rows,
        question: {
          datasource_key: "cashflow_by_category",
          dimensions: ["category"],
          metrics: ["expense"],
          filters: {},
          ...PERIOD,
        },
      },
    ],
    template_name: "Household report",
    template_description: "",
    from_date: PERIOD.from_date,
    to_date: PERIOD.to_date,
    generated_at: GENERATED,
    locale: "en",
    fx_estimate_currencies: [],
  };
}

const FILLED = [
  { category: "Groceries", expense: 120 },
  /* THE SHAPE THE PLANNER SENDS for a row without a category: the stored name, and the id the
     dictionary names it by. */
  { category: "Uncategorized", category_id: "cat_uncategorized", expense: 30 },
];
const WITH_HOLE = [...FILLED, { category: "Abroad", expense: null }];

function appendix(): HTMLElement {
  const node = document.querySelector<HTMLElement>(".report-page-appendix");
  if (!node) throw new Error("no appendix — nothing was measured");
  return node;
}

function cellsOf(root: ParentNode): Array<string | null> {
  return Array.from(root.querySelectorAll("tbody td")).map((td) => td.textContent);
}

describe("D7 (a): her F13 line under the appendix", () => {
  it("stands once under the whole appendix when a cell prints the mark", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payload(WITH_HOLE)} />);
    expect(cellsOf(appendix()), "the hole is printed as the mark").toContain(NOT_MEASURED);
    const lines = appendix().querySelectorAll("[data-dash-legend]");
    expect(lines.length).toBe(1);
    expect(lines[0]!.textContent).toContain(NOT_MEASURED);
    expect(lines[0]!.textContent).toMatch(/0[,.]00/);
    view.unmount();
  });

  it("is absent when every printed figure is a figure", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payload(FILLED)} />);
    expect(appendix().querySelector("[data-dash-legend]")).toBeNull();
    view.unmount();
  });
});

describe("D7 (b): the generated stamp is a date, not an ISO string", () => {
  it("prints the stamp the way every other date-time in the app is printed", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payload(FILLED)} />);
    const text = appendix().textContent ?? "";
    expect(text).not.toContain(GENERATED);
    expect(text).toContain(formatDateTime(GENERATED));
    const root = document.getElementById("report-builder-print-target")!;
    expect(root.getAttribute("data-report-generated-at")).toBe(formatDateTime(GENERATED));
    view.unmount();
  });
});

describe("D7 (c): the source is named in the reader's language", () => {
  it("prints the datasource's dictionary label, not its humanised key", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payload(FILLED)} />);
    const text = appendix().textContent ?? "";
    expect(text).toContain("Cash flow ·");
    expect(text).not.toContain("Cashflow By Category");
    view.unmount();
  });
});

describe("D7 (d): a category cell is named by its id, as the pie names its slices", () => {
  it("in the table block and in the appendix alike", () => {
    /* Since `en` became American (#1822) the dictionary spells the uncategorized row as the planner
       stores it, so a shipped category carries the difference: the ledger keeps its shipped name,
       and the dictionary names the id. */
    const rows = [
      ...FILLED,
      { category: "Reizen & Vakantie", category_id: "cat_travel", expense: 12 },
    ];
    const view = renderWithI18n(<ReportTemplatePrint payload={payload(rows)} />);
    const block = document.querySelector('article[data-widget-id="rows"]')!;
    for (const cells of [cellsOf(block), cellsOf(appendix())]) {
      expect(cells).toContain("Uncategorized");
      expect(cells).toContain("Travel & Vacations");
      expect(cells).not.toContain("Reizen & Vakantie");
      // A row without an id keeps its stored name: nothing is guessed.
      expect(cells).toContain("Groceries");
    }
    view.unmount();
  });
});
