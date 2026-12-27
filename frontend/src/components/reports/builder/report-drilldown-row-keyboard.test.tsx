/**
 * A row that opens the transactions behind it is reachable without a mouse (her R6, D16).
 *
 * THE SHAPE IS THE TRANSACTION TABLE'S (#995): no `role="button"` and no `aria-label`, because a
 * button role takes the row out of its table and a label on a row replaces its cells as the name
 * a reader hears. A focusable row with Enter and Space is the ordinary grid pattern.
 *
 * MEASURED BEFORE: `tbody tr` carried `onClick` and `cursor-pointer` and nothing else — no
 * tabindex, no key handler — so the click existed only for a pointer.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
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

function resolved(drilldownSupported: boolean): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "top_categories_by_spend",
      dataset: [
        { category: "Groceries", expense: -120 },
        { category: "Rent", expense: -900 },
      ],
      drilldown_supported: drilldownSupported,
    },
  ];
}

function renderDoc(widgets: ReportResolvedWidget[], onDrilldown: () => void) {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={widgets}
      templateName="Budget command centre"
      templateDescription="Where the money went"
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
      onDrilldown={onDrilldown}
    />,
  );
}

function bodyRows(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(".report-print-widget tbody tr"));
}

describe("a clickable table row is reachable from the keyboard (R6, D16)", () => {
  it("takes the focus, and opens on Enter and on Space", () => {
    const onDrilldown = vi.fn();
    const { container, unmount } = renderDoc(resolved(true), onDrilldown);
    const [first, second] = bodyRows(container);
    if (!first || !second) throw new Error("no rows rendered");

    expect(first.getAttribute("tabindex"), "the row cannot be reached by Tab").toBe("0");

    fireEvent.keyDown(first, { key: "Enter" });
    expect(onDrilldown).toHaveBeenCalledTimes(1);
    expect(onDrilldown.mock.calls[0]?.[1]).toMatchObject({ category: "Groceries" });

    // `fireEvent` returns `dispatchEvent`'s verdict: false means the key was claimed, so Space
    // did not also scroll the sheet.
    const notScrolled = fireEvent.keyDown(second, { key: " " });
    expect(onDrilldown).toHaveBeenCalledTimes(2);
    expect(onDrilldown.mock.calls[1]?.[1]).toMatchObject({ category: "Rent" });
    expect(notScrolled, "Space must not also scroll the sheet").toBe(false);
    unmount();
  });

  it("stays a row: no button role and no label over its cells (#995)", () => {
    const { container, unmount } = renderDoc(resolved(true), vi.fn());
    const [row] = bodyRows(container);
    if (!row) throw new Error("no rows rendered");
    expect(row.getAttribute("role")).toBeNull();
    expect(row.getAttribute("aria-label")).toBeNull();
    unmount();
  });

  it("offers nothing to the keyboard when there is nothing to open", () => {
    // Paper, an archived run, an unstamped payload: no handler reaches the row, so no tabindex,
    // and a key on it does nothing.
    const onDrilldown = vi.fn();
    const { container, unmount } = renderDoc(resolved(false), onDrilldown);
    const [row] = bodyRows(container);
    if (!row) throw new Error("no rows rendered");
    expect(row.hasAttribute("tabindex")).toBe(false);
    fireEvent.keyDown(row, { key: "Enter" });
    expect(onDrilldown).not.toHaveBeenCalled();
    unmount();
  });
});
