/**
 * What you arrange on the canvas is what the paper prints.
 *
 * THE DEFECT, MEASURED ON THE ARTEFACT. The year template puts three run-rate figures side by side
 * in one row; the exported PDF gave them a full-width card each, three deep, and left 40% of the
 * page empty below them. `config.layout` reached the printed document for its ORDER and nothing
 * else — one `.map` over it, into a single column — so every width and every row the reader set
 * was thrown away between the screen and the page.
 *
 * That is not a cosmetic gap. The owner chose this shape over an ordered document *because* what he
 * arranges is what prints, and all fourteen shipped reports use it: 74 of their 82 blocks share a
 * row with another. On paper that was 82 stacked blocks where 41 rows were designed.
 *
 * THE HEIGHT IS DELIBERATELY NOT A MAXIMUM HERE. `h` sizes a block on the canvas, and making it a
 * hard height on paper would clip a table that today runs on across the page break — the behaviour
 * `report-print-tables.test.tsx` exists to protect. A row is as tall as its tallest member. That is
 * a decision, stated rather than implied.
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

/** Two blocks beside each other on row 0, one full-width block on row 4 — the shape every
 *  shipped report is built from. */
const CONFIG: ReportTemplateConfig = {
  layout: [
    { widgetId: "a", x: 0, y: 0, w: 8, h: 4 },
    { widgetId: "b", x: 8, y: 0, w: 4, h: 4 },
    { widgetId: "c", x: 0, y: 4, w: 12, h: 3 },
  ],
  widgets: ["a", "b", "c"].map((id) => ({
    id,
    type: "table" as const,
    datasource: {
      key: "top_categories_by_spend",
      dimensions: ["category"],
      metrics: ["expense"],
      filters: {},
    },
    style: { title: `Block ${id}` },
  })),
};

const RESOLVED: ReportResolvedWidget[] = ["a", "b", "c"].map(
  (id) =>
    ({
      widget_id: id,
      widget_type: "table",
      datasource_key: "top_categories_by_spend",
      dataset: [{ category: "Rent", expense: 1200 }],
      question: {
        datasource_key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
        from_date: "2026-01-01",
        to_date: "2026-01-31",
        scope: null,
      },
    }) as unknown as ReportResolvedWidget,
);

function render() {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={RESOLVED}
      templateName="Arrangement"
      templateDescription=""
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-01-31T12:00:00Z"
    />,
  );
}

/** The printed block for a widget — the one in the document flow, not its appendix row. */
function block(id: string): HTMLElement {
  const found = document.querySelector(`.report-document-flow [data-widget-id="${id}"]`);
  if (!found) throw new Error(`no printed block for widget ${id}`);
  return found as HTMLElement;
}

describe("the printed document", () => {
  it("keeps two blocks in one row when the canvas puts them there", () => {
    const view = render();

    expect(block("a").parentElement, "two blocks arranged side by side print inside one row").toBe(
      block("b").parentElement,
    );
    expect(
      block("c").parentElement,
      "and a block on its own row is not folded into theirs",
    ).not.toBe(block("a").parentElement);

    const rows = document.querySelectorAll(".report-document-flow > [data-print-row]");
    expect(rows.length, "three blocks in two designed rows print as two rows").toBe(2);
    view.unmount();
  });

  it("gives each block the share of the width it was given", () => {
    const view = render();

    /* THE SHARE, NOT THE PIXELS. jsdom lays nothing out, so a measured width would be zero for
       every element on the page; the declared basis is what Chromium reads and is what a test can
       honestly assert. Eight of twelve columns and four of twelve — the same fractions the canvas
       hands to `grid-column: span`. */
    // jsdom 30 keeps the full fraction, jsdom 31 rounds a percentage to four decimals.
    const share = (id: string) => {
      const basis = block(id).style.flexBasis;
      expect(basis).toMatch(/%$/);
      return Number.parseFloat(basis);
    };
    expect(share("a"), "eight columns of twelve").toBeCloseTo((8 / 12) * 100, 3);
    expect(share("b"), "four columns of twelve").toBeCloseTo((4 / 12) * 100, 3);
    expect(block("c").style.flexBasis, "and a full-width block takes the whole line").toBe("100%");
    view.unmount();
  });
});
