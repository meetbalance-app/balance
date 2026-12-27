/**
 * THE FOOTER COUNTS WHAT PRINTS.
 *
 * Her §21: an empty sheet exists on the canvas and does not go in the file ("een blanco vel in
 * een bestand ziet eruit als een fout"). The studio strips it on export — and the footers were
 * numbered through it, so a two-sheet file read `1 / 3` and `3 / 3`. Measured 13 September
 * (status readers, §21 row 53). The strip below is the studio's own rule, applied here so the
 * test measures the numbering the file gets and not a copy of it.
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

function widget(id: string) {
  return {
    id,
    type: "table",
    datasource: {
      key: "top_categories_by_spend",
      dimensions: ["category"],
      metrics: ["expense"],
      filters: {},
    },
    style: { title: id },
  };
}

function answer(id: string): ReportResolvedWidget {
  return {
    widget_id: id,
    widget_type: "table",
    datasource_key: "top_categories_by_spend",
    total_rows: 1,
    dataset: [{ category: "Huur", expense: 1425.5 }],
    question: {
      datasource_key: "top_categories_by_spend",
      dimensions: ["category"],
      metrics: ["expense"],
      filters: {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
      scope: null,
    },
  } as unknown as ReportResolvedWidget;
}

const CONFIG = {
  layout: [
    { widgetId: "A", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "B", x: 0, y: 4, w: 12, h: 4 },
  ],
  widgets: [widget("A"), widget("B")],
  // Sheet two is the reader's empty page, between the two that hold a block.
  pages: [["A"], [], ["B"]],
} as unknown as ReportTemplateConfig;

/** The studio's own strip (`collectPdfExportPayload`), as a function. */
function exportClone(stack: Element): HTMLElement {
  const clone = stack.cloneNode(true) as HTMLElement;
  for (const node of Array.from(clone.querySelectorAll("[data-paper-chrome]"))) node.remove();
  for (const sheet of Array.from(clone.querySelectorAll<HTMLElement>("[data-paper-page]"))) {
    if (sheet.querySelector("[data-empty-page]")) (sheet.parentElement ?? sheet).remove();
  }
  return clone;
}

const footers = (root: Element) =>
  Array.from(root.querySelectorAll("[data-paper-page] footer")).map((footer) =>
    footer.querySelector("span.tabular")?.textContent?.replace(/\s+/g, " ").trim(),
  );

describe("an empty sheet between two printed ones", () => {
  it("is drawn on the canvas, and the file that leaves counts two", () => {
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={CONFIG}
        resolvedWidgets={[answer("A"), answer("B")]}
        period={PERIOD}
        templateName="Twee vellen"
        templateDescription=""
        selectedWidgetId="A"
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
        onInsertPageAfter={vi.fn()}
        onDuplicatePage={vi.fn()}
        onDeletePage={vi.fn()}
      />,
    );
    const stack = document.querySelector("[data-paper-stack]")!;
    expect(stack.querySelectorAll("[data-paper-page]").length, "three sheets on screen").toBe(3);
    expect(stack.querySelector("[data-empty-page]"), "the empty one is marked").not.toBeNull();

    const clone = exportClone(stack);
    expect(clone.querySelectorAll("[data-paper-page]").length, "two sheets in the file").toBe(2);
    expect(footers(clone), "numbered as the file's own pages").toEqual(["1 / 2", "2 / 2"]);
    view.unmount();
  });
});
