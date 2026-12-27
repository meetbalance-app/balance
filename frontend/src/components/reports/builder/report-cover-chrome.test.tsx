/**
 * Page one is a cover, and a section heading is not a widget inspector.
 *
 * HER SPEC, verbatim in substance: "Een voorblad: titel, periode, de rekeningen die het rapport
 * dekt, verder leeg. Geen meta-strook (Dekking / Grootste sectie / Sterkste signaal) — dat is
 * informatie OVER het rapport, niet voor de lezer. Ook geen genummerde widget-chips (01/02/03) en
 * geen grafiektype-label (STROOM/DONUT/RADAR) boven een sectie — dat is bouwer-chroom, geen
 * inhoud."
 *
 * All three are things the BUILDER knows and the reader does not need: how full the document is,
 * which section has the most rows, which widget type drew a picture. A reader holding a printed
 * household report has no use for any of it, and each one costs space at the top of the page where
 * the content should start.
 *
 * WHAT IS DELIBERATELY LEFT ALONE: the table of contents keeps its numbering. She asked for no
 * numbered chip ABOVE A SECTION; a contents list that numbers its entries is a contents list.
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

const CONFIG: ReportTemplateConfig = {
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 6, h: 4 },
    { widgetId: "w2", x: 6, y: 0, w: 6, h: 4 },
  ],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["income", "expense", "net"],
        filters: {},
      },
      style: { title: "Spend by category" },
    },
    {
      id: "w2",
      type: "pie",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "Where it went" },
    },
  ],
};

const RESOLVED: ReportResolvedWidget[] = CONFIG.widgets.map((w) => ({
  widget_id: w.id,
  widget_type: w.type,
  datasource_key: w.datasource!.key,
  question: {
    datasource_key: w.datasource!.key,
    dimensions: w.datasource!.dimensions,
    metrics: w.datasource!.metrics,
    filters: w.datasource!.filters,
    from_date: "2026-01-01",
    to_date: "2026-01-31",
  },
  dataset: [{ category: "Groceries", income: 0, expense: 120, net: -120 }],
}));

function renderDoc() {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={RESOLVED}
      templateName="Household report"
      templateDescription="A complete household story"
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
    />,
  );
}

describe("the printed report carries no builder chrome", () => {
  it("has no coverage / largest-section / strongest-signal strip", () => {
    const { unmount } = renderDoc();
    expect(
      document.querySelector(".report-print-ribbon"),
      "the meta strip is information about the report, not for its reader",
    ).toBeNull();
    const text = document.body.textContent ?? "";
    for (const phrase of ["Coverage", "Largest section", "Strongest signal"]) {
      expect(text, `"${phrase}" belongs to the builder, not to the document`).not.toContain(phrase);
    }
    unmount();
  });

  it("numbers no section heading", () => {
    const { unmount } = renderDoc();
    const headings = Array.from(document.querySelectorAll(".report-print-widget h4")).map((h) =>
      (h.textContent ?? "").replace(/\s+/g, " ").trim(),
    );
    expect(headings.length, "the fixture must produce section headings to check").toBeGreaterThan(
      0,
    );
    for (const heading of headings) {
      /* NO \b HERE. The first version asserted /^\d{2}\b/ against "01Spend by category": the
         boundary sits between "1" and "S", which are both word characters, so it never matched
         and the test passed against the very chrome it was written to remove. */
      expect(
        heading,
        `a section heading names its content, not its position — got "${heading}"`,
      ).not.toMatch(/^\d{2}/);
    }
    unmount();
  });

  it("labels no section with the chart type that drew it", () => {
    const { unmount } = renderDoc();
    const headers = Array.from(document.querySelectorAll(".report-print-widget header")).map((h) =>
      (h.textContent ?? "").replace(/\s+/g, " ").trim(),
    );
    expect(headers.length, "the fixture must produce section headers to check").toBeGreaterThan(0);
    // The fixture deliberately holds a table and a pie: both type labels would show if any does.
    for (const header of headers) {
      for (const label of ["Table", "Donut", "Pie", "Flow", "Radar", "Scatter"]) {
        expect(
          header,
          `"${label}" says how the picture was drawn, which is not what the section is about`,
        ).not.toContain(label);
      }
    }
    unmount();
  });

  it("still lists its sections in the contents", () => {
    const { unmount } = renderDoc();
    const text = document.body.textContent ?? "";
    expect(
      text,
      "removing builder chrome must not remove the report's own contents list",
    ).toContain("Spend by category");
    unmount();
  });
});
