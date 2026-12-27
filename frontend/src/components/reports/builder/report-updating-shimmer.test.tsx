/**
 * HER §19, DURING `BIJWERKEN`: "de schittering over de bloklichamen, titels en assen blijven
 * staan, het papier verspringt niet." The canvas lays the system's one waiting shimmer over each
 * data block's body for exactly as long as the fetch runs; a note reads nothing and gets none.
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

const CONFIG = {
  layout: [
    { widgetId: "t1", x: 0, y: 0, w: 6, h: 5 },
    { widgetId: "n1", x: 6, y: 0, w: 6, h: 2 },
  ],
  widgets: [
    {
      id: "t1",
      type: "table",
      datasource: {
        key: "transactions_by_category",
        dimensions: ["category"],
        metrics: ["amount"],
      },
      style: { title: "Where it went" },
    },
    {
      id: "n1",
      type: "note",
      datasource: { key: "none", dimensions: [], metrics: [], filters: {} },
      style: { text: "July was the roof." },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER = {
  widget_id: "t1",
  widget_type: "table",
  datasource_key: "transactions_by_category",
  total_rows: 1,
  question: {
    datasource_key: "transactions_by_category",
    dimensions: ["category"],
    metrics: ["amount"],
    filters: {},
    from_date: PERIOD.fromDate,
    to_date: PERIOD.toDate,
  },
  dataset: [{ category: "Groceries", amount: 312.4 }],
} as unknown as ReportResolvedWidget;

function canvas(updating: boolean) {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={[ANSWER]}
      period={PERIOD}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
      updating={updating}
    />,
  );
}

describe("the shimmer while Bijwerken fetches (§19)", () => {
  it("lies over the data block's body and not over the note", () => {
    const { unmount } = canvas(true);
    const shimmers = document.querySelectorAll("[data-block-shimmer]");
    expect(shimmers.length, "one data block, one shimmer").toBe(1);
    const body = shimmers[0]!.closest(".report-block-body");
    expect(body, "over the body, under the head").not.toBeNull();
    expect(body?.closest("article")?.textContent, "the old figures stay underneath").toContain(
      "Groceries",
    );
    expect(document.body.textContent, "the note is untouched").toContain("July was the roof.");
    unmount();
  });

  it("is gone when nothing is being fetched", () => {
    const { unmount } = canvas(false);
    expect(document.querySelectorAll("[data-block-shimmer]").length).toBe(0);
    unmount();
  });
});
