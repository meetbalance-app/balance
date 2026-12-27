/**
 * The canvas draws the report, not a picture of one (#688).
 *
 * WHAT IT DREW BEFORE. Every card on the canvas rendered `MINI_SERIES` — 1200, 1400, 1600, 1500 —
 * or `PIE_SERIES` 42/28/18/12, whatever the block was and whatever the reader's own figures were.
 * The document below it rendered nothing at all until "Update preview" was pressed. So the first
 * thing the builder ever showed anyone was six invented numbers and an empty space, which is a
 * worse answer to "why would I make a report here" than showing nothing at all.
 *
 * The designer's choice 3c settles it: the canvas becomes the page. This is the first piece of that
 * — the block the reader drags is now rendered by the same component the printed page uses, so it
 * inherits three behaviours that were built for the page and never reached the canvas: the refusal
 * when the settings have moved since the answer, the empty-dataset state, and the "+N more" that
 * names rows the datasource did not hand over.
 *
 * Tested on `LayoutGridCanvas` directly rather than through the studio, because the studio can only
 * reach a table widget through five UI steps and this is a question about the canvas.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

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
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 6, h: 5 },
    { widgetId: "w2", x: 6, y: 0, w: 6, h: 5 },
  ],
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
    {
      id: "w2",
      type: "table",
      datasource: {
        key: "transactions_by_category",
        dimensions: ["category"],
        metrics: ["amount"],
      },
      style: { title: "Not asked yet" },
    },
  ],
} as unknown as ReportTemplateConfig;

function answerFor(widgetId: string, rows: number, totalRows: number): ReportResolvedWidget {
  return {
    widget_id: widgetId,
    widget_type: "table",
    datasource_key: "transactions_by_category",
    total_rows: totalRows,
    question: {
      datasource_key: "transactions_by_category",
      dimensions: ["category"],
      metrics: ["amount"],
      filters: {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
    },
    dataset: Array.from({ length: rows }, (_, i) => ({
      category: `Category ${i + 1}`,
      amount: 100 + i,
    })),
  } as unknown as ReportResolvedWidget;
}

function canvas(resolved: ReportResolvedWidget[]) {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={resolved}
      period={PERIOD}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

describe("a block with an answer draws the answer", () => {
  it("puts the dataset's own rows on the canvas", () => {
    const { unmount } = canvas([answerFor("w1", 3, 3)]);
    expect(document.body.textContent).toContain("Category 1");
    unmount();
  });

  it("draws none of the invented figures the placeholder used", () => {
    const { unmount } = canvas([answerFor("w1", 3, 3)]);
    // MINI_SERIES was 1200/1400/1600/1500 and PIE_SERIES 42/28/18/12. A block with real rows may
    // not show any of them — the point of the change is that nothing on the canvas is made up.
    const block = document.querySelector('[data-widget-id="w1"]');
    // ASSERT THE INSTRUMENT FIRST. The first version of this selected an attribute the card did not
    // carry, read `?? ""`, and passed on an empty string — an assertion that could not fail.
    expect(block, "the canvas must expose which block is which").not.toBeNull();
    const drawn = block?.textContent ?? "";
    expect(drawn, "the block drew nothing at all — the assertion below would be empty").toContain(
      "Category 1",
    );
    expect(drawn).not.toMatch(/1[.,]?[24]00/);
    unmount();
  });

  it("names the rows the datasource did not hand over, instead of clipping them", () => {
    // Inherited from the printed page: 3 rows delivered of 40 the datasource had.
    const { unmount } = canvas([answerFor("w1", 3, 40)]);
    const omitted = document.querySelector("[data-rows-omitted]");
    expect(omitted?.getAttribute("data-rows-omitted")).toBe("37");
    expect(omitted?.textContent).toContain("37");
    unmount();
  });
});

describe("a block with no answer says so", () => {
  it("marks itself unresolved rather than drawing a shape that looks like data", () => {
    const { unmount } = canvas([answerFor("w1", 3, 3)]);
    const marks = document.querySelectorAll("[data-canvas-unresolved]");
    expect(marks.length, "exactly the block nobody asked about").toBe(1);
    unmount();
  });

  it("marks every block when nothing has been resolved at all", () => {
    const { unmount } = canvas([]);
    expect(document.querySelectorAll("[data-canvas-unresolved]").length).toBe(2);
    unmount();
  });
});

describe("a stale answer is refused on the canvas, as it is on the page", () => {
  it("does not draw an answer to a question the block no longer asks", () => {
    const stale = answerFor("w1", 3, 3);
    (stale.question as { metrics: string[] }).metrics = ["something_else"];
    const { unmount } = canvas([stale]);
    // The dataset still has rows — which is the dangerous case, because a renderer that falls back
    // to "any numeric column" would draw them under the wrong heading.
    expect(document.body.textContent).not.toContain("Category 1");
    unmount();
  });
});
