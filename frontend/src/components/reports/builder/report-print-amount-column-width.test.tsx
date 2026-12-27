/**
 * TOETS G12 — "de bedragkolom is zo breed als zijn grootste waarde" (her §26.5, second half).
 *
 * A column that may break cannot reserve the width of its largest figure, so the contract is
 * carried by the cells: every figure cell is `whitespace-nowrap` with one digit width
 * (`tabular`), its head is aligned the way its cells are, and the figure is printed whole —
 * `€ 1.234.567,89`, never `€ 1,2M`, because the paper's kind is `exact` (design-system.md, the
 * paper exception). jsdom cannot measure a column, so a seven-digit amount is the case and the
 * class list is the measurement; the pixels are TOETS G12 on :3010.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { formatEur } from "@/lib/utils";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { renderWithI18n } from "@/test/render";
import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const SEVEN_DIGITS = 1234567.89;

const CONFIG = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense", "transaction_count"],
      },
      style: { title: "Where the money went" },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER = [
  {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "top_categories_by_spend",
    question: {
      datasource_key: "top_categories_by_spend",
      dimensions: ["category"],
      metrics: ["expense", "transaction_count"],
      filters: {},
      from_date: "2026-01-01",
      to_date: "2026-01-31",
    },
    dataset: [
      { category: "Housing", expense: SEVEN_DIGITS, transaction_count: 3 },
      { category: "Coffee", expense: 5, transaction_count: 1 },
    ],
  },
] as unknown as ReportResolvedWidget[];

describe("TOETS G12 — the amount column is as wide as its largest value", () => {
  it("prints the seven-digit amount whole, on one line, in a column whose head sits over its figures", () => {
    const view = renderWithI18n(
      <ReportPrintDocument
        config={CONFIG}
        resolvedWidgets={ANSWER}
        templateName="Household report"
        templateDescription=""
        fromDate="2026-01-01"
        toDate="2026-01-31"
        generatedAt="2026-02-15T10:00:00"
      />,
    );
    const table = document.querySelector<HTMLElement>('[data-widget-id="w1"] table');
    if (!table) throw new Error("the table block did not render");

    const whole = formatEur(SEVEN_DIGITS, "exact");
    const abbreviated = formatEur(SEVEN_DIGITS, "row");
    expect(abbreviated, "the instrument: the row kind would abbreviate this figure").not.toBe(
      whole,
    );
    const figures = Array.from(
      table.querySelectorAll<HTMLElement>('tbody td[data-numeric="true"]'),
    );
    expect(figures.length, "the instrument: figure cells were drawn").toBeGreaterThanOrEqual(4);
    const texts = figures.map((td) => (td.textContent ?? "").trim());
    expect(texts, "the largest value is printed whole").toContain(whole);
    expect(texts, "the largest value is never abbreviated on paper").not.toContain(abbreviated);

    for (const td of figures) {
      expect(td.className, `${td.textContent} may not wrap`).toMatch(/\bwhitespace-nowrap\b/);
      expect(td.className, `${td.textContent} keeps one digit width`).toMatch(/\btabular\b/);
      expect(td.className, `${td.textContent} is right-aligned`).toMatch(/\btext-right\b/);
      expect(td.innerHTML, "no break inside a figure").not.toMatch(/<br|<wbr/);
    }
    /* THE HEAD OVER A FIGURE COLUMN IS ALIGNED LIKE ITS FIGURES and does not wrap either — a
       head that breaks onto two lines is a column whose width the reader cannot read off. */
    const heads = Array.from(table.querySelectorAll<HTMLElement>('thead th[data-numeric="true"]'));
    expect(heads.length, "the instrument: two figure columns have a head").toBe(2);
    for (const th of heads) {
      expect(th.className, `${th.textContent} head is right-aligned`).toMatch(/\btext-right\b/);
      expect(th.className, `${th.textContent} head does not wrap`).toMatch(/\bwhitespace-nowrap\b/);
    }
    view.unmount();
  });
});
