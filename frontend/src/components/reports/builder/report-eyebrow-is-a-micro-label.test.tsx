/**
 * An eyebrow on a report sheet is a MICRO-LABEL — her ruling of 9 September 2026, question 16.
 *
 * Five eyebrows in `report-print-document.tsx` were 10.5-11.5px, spaced, muted and in SENTENCE
 * case, where R28 says a small label is 10.5px, `.09em`, weight 600 and UPPERCASE. Which of the two
 * was wrong could not be read off the code, so it was put to her rather than guessed, and her
 * reason settles it without anyone arguing about what looks better on paper:
 *
 *   "De bouwer is een voorvertoning van de PDF. Wijken die twee af, dan is de voorvertoning per
 *    definitie fout - wat de lezer krijgt is het vel, niet het scherm waarop het gemaakt is."
 *
 * She adds why it is not a second kind of label even though paper is another surface: A15 gives the
 * builder its own type ladder because paper asks for different SIZES - running body text, a second
 * heading level, print measures. An eyebrow does on a sheet exactly what it does on a card, which
 * is name the block under it, and that is a FORM, not a size.
 *
 * WHY THIS FILE EXISTS. `check-micro-label.mjs` cannot see a micro-label that has lost its
 * uppercase - that is a design question about the rendered page, not a fact in a class list - so
 * nothing mechanical was holding these five. The class is what carries all four properties at once,
 * so asserting the class is asserting her whole ruling; asserting the four separately would pass on
 * a hand-rolled copy, which is the thing R28 exists to stop.
 *
 * THREE OF THE FIVE ARE GONE, and that is her own answer to the measurement this ruling produced.
 * Putting the class on them was right and did not go far enough: the three cover labels sat on a
 * sheet the PDF never prints, so they were tidy lines the reader never receives. Her question 3 of
 * 10 September: "Het vel toont ze niet, want het zijn geen labels - het zijn velden. (…) Het
 * voorbladvel in de bouwer toont wat de PDF drukt."
 *
 * WHAT IS LEFT IS THE HALF SHE KEPT: the KPI block label on a content page is literally the same
 * element in the exported file, so her reason applies to it at its strongest. The simulation strip
 * on the intro sheet was the other one, and it left with scenario planning (#1392). This file asserts
 * the three are absent and that no spaced small label on the sheet goes without the class.
 *
 * THE VALUE SELECTORS STAY ON THEIR ELEMENTS. `report-pdf-finish.ts` builds the cover from
 * `.report-cover-period` and the footer from `.report-cover-domain`; a tidy-up that dropped one
 * while changing a class would export a cover with a hole in it and nothing would fail.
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
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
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

describe("an eyebrow on a report sheet", () => {
  it("draws none of the three cover labels, because the PDF prints none of them", () => {
    /* HER QUESTION 3, and it supersedes the first version of this case, which required all three to
       carry the class. Carrying it was right; being there at all was not. */
    const { unmount } = renderDoc();

    for (const selector of [
      ".report-cover-kicker",
      ".report-cover-scenario-label",
      ".report-cover-period-label",
    ]) {
      expect(
        document.querySelector(selector),
        `${selector} labels a sheet the reader never receives`,
      ).toBeNull();
    }
    unmount();
  });

  it("keeps the value selectors the finisher actually builds the cover from", () => {
    /* The labels went; these did not, and the difference is the whole of why the removal was safe:
       `meta.eyebrow` and `meta.periodLabel` were read into the metadata and used nowhere, while
       these two build the cover's period line and the document footer. */
    const { unmount } = renderDoc();

    for (const selector of [
      ".report-cover-title",
      ".report-cover-period",
      ".report-cover-domain",
    ]) {
      expect(
        document.querySelector(selector),
        `${selector} is read by the exporter`,
      ).not.toBeNull();
    }
    unmount();
  });

  it("leaves no spaced, muted small label on the sheet without the class", () => {
    /* The shape that was there: a hand-rolled copy of R28 that got the size and the tracking and
       lost the case. It is asserted as an ABSENCE because a new sheet is built by copying the one
       beside it, which is how 129 of these accumulated before the class existed (#261). */
    const { unmount } = renderDoc();

    /* COUNT WHAT WAS SCANNED FIRST. An absence asserted over an empty render agrees with itself:
       two nothings match. These two lines are the positive control, and they are the difference
       between "no hand-rolled label on the sheet" and "no sheet". */
    expect(document.querySelectorAll(".report-page-cover").length, "the cover rendered").toBe(1);
    const scanned = document.querySelectorAll("[class]").length;
    expect(scanned, "and the document under it is a real one").toBeGreaterThan(50);

    const handRolled = [...document.querySelectorAll('[class*="tracking-wide"]')].filter((el) =>
      /text-\[1[01]\.5px\]/.test(el.className),
    );
    expect(
      handRolled.map((el) => el.className),
      `a small spaced label takes \`label-micro\`, never a copy of what it sets (${scanned} scanned)`,
    ).toEqual([]);
    unmount();
  });
});
