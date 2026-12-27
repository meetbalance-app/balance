/**
 * An EMPTY table keeps its column heads — her `ANTWOORD-leeg-blok-selectie-ongedaan.md` §1:
 * "Kolomkoppen van een tabel blijven staan, zodat te zien is wat er gestaan zou hebben."
 *
 * MEASURED BEFORE THIS TEST: the renderer answered an empty dataset with the notice alone, before
 * its table branch was reached, and the two key detectors it draws heads from both answer `[]` on
 * zero rows — so an empty table was one sentence in a frame, and a reader could not see what
 * would have stood there. The canvas did the same a step earlier, drawing the notice for any
 * `empty_reason` before the renderer was asked. The heads now come from the QUESTION, on both.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { LayoutGridCanvas } from "./layout-grid-canvas";
import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "Overspending categories" },
    },
  ],
};

/** The planner's answer to a month with nothing in it: no rows, and it says why. */
const EMPTY: ReportResolvedWidget = {
  widget_id: "w1",
  widget_type: "table",
  datasource_key: "top_categories_by_spend",
  dataset: [],
  total_rows: 0,
  empty_reason: "no_rows",
  question: {
    datasource_key: "top_categories_by_spend",
    dimensions: ["category"],
    metrics: ["expense"],
    filters: {},
    from_date: PERIOD.fromDate,
    to_date: PERIOD.toDate,
  },
};

/** What block w1 drew: its heads (text and alignment), its body rows, and its notice. */
function drawnIn(root: ParentNode) {
  const block = root.querySelector('[data-widget-id="w1"]');
  expect(block, "the block must be on the page before its heads can be").not.toBeNull();
  const heads = [...block!.querySelectorAll("thead th")];
  return {
    heads: heads.map((th) => th.textContent),
    numeric: heads.map((th) => th.getAttribute("data-numeric")),
    bodyRows: block!.querySelectorAll("tbody tr").length,
    notice: block!.querySelector("[data-block-notice]")?.getAttribute("data-block-notice"),
  };
}

describe("an empty table keeps its column heads", () => {
  it("on the printed page, from the question, with the reason under them", () => {
    const { container, unmount } = renderWithI18n(
      <ReportPrintDocument
        config={CONFIG}
        resolvedWidgets={[EMPTY]}
        templateName="Budget command centre"
        templateDescription="Where the money went"
        fromDate={PERIOD.fromDate}
        toDate={PERIOD.toDate}
        generatedAt="2026-02-15T10:00:00"
      />,
    );
    const drawn = drawnIn(container);
    expect(drawn.heads).toEqual(["Category", "Expense"]);
    expect(drawn.numeric).toEqual(["false", "true"]);
    expect(drawn.bodyRows).toBe(0);
    expect(drawn.notice).toBe("no_rows");
    unmount();
  });

  it("on the canvas, which is the sheet", () => {
    const { container, unmount } = renderWithI18n(
      <LayoutGridCanvas
        config={CONFIG}
        resolvedWidgets={[EMPTY]}
        period={PERIOD}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    const drawn = drawnIn(container);
    expect(drawn.heads).toEqual(["Category", "Expense"]);
    expect(drawn.numeric).toEqual(["false", "true"]);
    expect(drawn.notice).toBe("no_rows");
    unmount();
  });
});
