/**
 * THE DATA APPENDIX NAMES THE POPULATION, NOT THE DELIVERY (rule 45, #788).
 *
 * `_apply_row_limit` cuts a datasource server-side and stamps the whole on `total_rows`. The send
 * route's appendix line read "{rows} rows" over the rows it was handed — 500 of a datasource
 * holding 2,617 — so the one section that exists to make a figure checkable told the auditor a
 * population that was itself a cap. The canvas appendix (`report-appendix.ts`) already names the
 * cut through the table renderer; this is the other route, `ReportPrintDocument`'s own appendix,
 * which the headless send still renders.
 *
 * The count sits on a `data-` attribute as well as in the sentence, so the fact can be read in
 * any locale without re-encoding the English wording.
 */
import { describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";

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

/** Three rows handed over; `totalRows` is what the datasource held before the cut. */
function resolvedWith(totalRows?: number): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "top_categories_by_spend",
      dataset: [
        { category: "Groceries", expense: -410 },
        { category: "Dining", expense: -120 },
        { category: "Transport", expense: -85 },
      ],
      ...(totalRows === undefined ? {} : { total_rows: totalRows }),
    },
  ];
}

function renderDoc(widgets: ReportResolvedWidget[]) {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={widgets}
      templateName="Budget command centre"
      templateDescription="Where the money went"
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
    />,
  );
}

/** The one appendix entry's summary line, its text with the thousands separators stripped. */
function summaryLine(container: HTMLElement): { line: HTMLElement; text: string } {
  const line = container.querySelector<HTMLElement>(".report-print-appendix [data-rows-total]");
  if (!line) throw new Error("the appendix line carries no population attribute");
  return { line, text: (line.textContent ?? "").replace(/[.,\u202f\u00a0]/g, "") };
}

describe("the data appendix and the rows behind a figure", () => {
  it("says how many rows it was handed of how many the datasource held", () => {
    const { container, unmount } = renderDoc(resolvedWith(2617));
    const { line, text } = summaryLine(container);
    expect(line.getAttribute("data-rows-shown")).toBe("3");
    expect(line.getAttribute("data-rows-total")).toBe("2617");
    expect(text, "the sentence names both, delivered first").toContain("3 of 2617 rows");
    unmount();
  });

  it("keeps the plain count on a payload with no total — it cannot claim what it never got", () => {
    const { container, unmount } = renderDoc(resolvedWith());
    const { line, text } = summaryLine(container);
    expect(line.getAttribute("data-rows-total")).toBe("3");
    expect(text).toContain("3 rows");
    expect(text, "no second number to reconcile against").not.toContain(" of ");
    unmount();
  });
});
