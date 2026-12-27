/**
 * The block says what does not fit, and it is not the sentence the page already had (#688, `3c`).
 *
 * Two omissions, two sentences, and conflating them would tell the reader to do something that
 * cannot help:
 *   · `+N more` — rows the DATASOURCE withheld at its row limit. A taller block does not bring
 *     those back; they are not in the payload.
 *   · `+N rows not visible · make this block taller` — rows that do not fit the box the reader
 *     dragged. This one has a remedy, and names it.
 *
 * The arithmetic lives in `overflow-rows.test.ts`, where it can be measured without a layout engine.
 * What is asserted here is the RENDERING, with the measurement stubbed — because jsdom computes no
 * layout at all, and a test that let it try would assert that nothing is ever clipped.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

vi.mock("./overflow-rows", async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  measureHiddenContent: () => hidden,
}));

let hidden: { clipped: boolean; rows: number | null } = { clipped: false, rows: null };

import { LayoutGridCanvas } from "./layout-grid-canvas";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 2 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "transactions_by_category",
        dimensions: ["category"],
        metrics: ["amount"],
      },
      style: { title: "Where it went" },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER = {
  widget_id: "w1",
  widget_type: "table",
  datasource_key: "transactions_by_category",
  total_rows: 3,
  question: {
    datasource_key: "transactions_by_category",
    dimensions: ["category"],
    metrics: ["amount"],
    filters: {},
    from_date: PERIOD.fromDate,
    to_date: PERIOD.toDate,
  },
  dataset: [
    { category: "Groceries", amount: 100 },
    { category: "Energy", amount: 60 },
    { category: "Transport", amount: 40 },
  ],
} as unknown as ReportResolvedWidget;

function canvas() {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={[ANSWER]}
      period={PERIOD}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

const line = () => document.querySelector("[data-canvas-clipped]");

describe("a block too short for its content", () => {
  it("says how many rows are out of view", () => {
    hidden = { clipped: true, rows: 12 };
    const { unmount } = canvas();
    const el = line();
    expect(el, "a clipped block must say so").not.toBeNull();
    expect(el?.getAttribute("data-canvas-clipped")).toBe("12");
    expect(el?.textContent).toContain("12");
    /* THE REMEDY CLAUSE IS GONE, and the assertion moved WITH the design rather than being
       dropped: it read "make this block taller" over a resize handle her §5 abolishes ("Formaat is
       geen bediening"). What must still hold is that the two omissions never share a sentence — a
       count of rows the DATASOURCE withheld, and a count of rows that do not fit here. So this now
       asserts the distinction itself, which is the thing that was ever worth holding. */
    expect(el?.textContent).not.toMatch(/\bmore\b/i);
    expect(el?.textContent?.toLowerCase()).toContain("not shown here");
    unmount();
  });

  it("says something is cut off without a count when there are no rows to count", () => {
    hidden = { clipped: true, rows: null };
    const { unmount } = canvas();
    expect(line()?.getAttribute("data-canvas-clipped")).toBe("unknown");
    // Never "+0 rows", which is a claim the reader cannot check and which is false besides.
    expect(line()?.textContent).not.toContain("0");
    unmount();
  });

  it("says nothing when everything fits", () => {
    hidden = { clipped: false, rows: null };
    const { unmount } = canvas();
    expect(line(), "a block that fits must not carry a warning").toBeNull();
    unmount();
  });
});

describe("the two omissions keep two sentences", () => {
  it("does not reuse the page's wording for rows the datasource withheld", () => {
    expect(en.reports.builderUi.canvasClippedRows).not.toBe(en.reports.builderUi.moreCount);
    expect(en.reports.builderUi.moreCount.toLowerCase()).not.toContain("taller");
  });
});

describe("and only on a block that can continue (§5)", () => {
  /* HER RULE: "Een tabel breekt tussen rijen. Een donut, een lijn of een spreiding heeft geen
     rijen, en een halve grafiek is geen grafiek" — a chart that does not fit moves whole to the
     next sheet, so there is nothing for a reader to be told.

     FOUND BY LOOKING, the moment the canvas started drawing the SHEET's shape rather than the
     screen's: her printed money flow has a scrolling descendant, so the measurement reported it
     clipped and the block said "not everything fits" under a picture that was complete. A sentence
     about rows, on a shape that has none, about a thing that had not happened — and every test in
     this file stayed green, because they all mount a table. */
  function chart() {
    const config = {
      layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 5 }],
      widgets: [
        {
          id: "w1",
          type: "sankey",
          datasource: {
            key: "money_flow",
            dimensions: ["source", "target"],
            metrics: ["amount"],
            filters: {},
          },
          style: { title: "Money flow" },
        },
      ],
    } as unknown as ReportTemplateConfig;
    return renderWithI18n(
      <LayoutGridCanvas
        config={config}
        resolvedWidgets={[
          {
            widget_id: "w1",
            widget_type: "sankey",
            datasource_key: "money_flow",
            dataset: [
              { source: "Salary", target: "Income", amount: 4000 },
              { source: "Income", target: "Housing", amount: 1400 },
            ],
          } as unknown as ReportResolvedWidget,
        ]}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
  }

  it("says nothing on a chart, however the box measures", () => {
    hidden = { clipped: true, rows: null };
    const { unmount } = chart();
    expect(
      document.querySelector("[data-canvas-clipped]"),
      "a chart moves whole; it never continues, so there is nothing to say",
    ).toBeNull();
    unmount();
  });

  it("still says it on a table, which is the block the sentence is for", () => {
    hidden = { clipped: true, rows: 12 };
    const { unmount } = canvas();
    expect(document.querySelector("[data-canvas-clipped]")).not.toBeNull();
    unmount();
  });
});
