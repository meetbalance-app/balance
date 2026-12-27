/**
 * RULE 59 — the appendix that lets a figure be checked.
 *
 * A kpi block prints one figure and nothing under it, so the data appendix is the reader's only
 * way to check it. For that block the appendix lists the rows the figure was summed from, each
 * amount in the money face the headline wears, and its own total IS the headline — a reader who
 * adds the column arrives at the figure the report carries, not at a sum of whichever rows the
 * table happened to show. Held on the mailed route, the one surface this appendix goes out on:
 * report_subscriptions.py → generate_template_pdf_bytes → /render/report-template →
 * ReportPrintDocument.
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
      type: "kpi",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "Spending" },
    },
  ],
};

/** Four amounts a reader can add by hand: 10.50 + 20.25 + 30.00 + 40.00 = 100.75. Cents on two
 *  of them, so a face that drops the decimals shows. Magnitudes, as the expense datasource sends
 *  them. The faces are what the source locale prints; the separator and the space after the
 *  symbol are the locale's business, so the patterns allow either. */
const AMOUNTS = [10.5, 20.25, 30, 40];
const FACES = [/^€\s?10[.,]50$/, /^€\s?20[.,]25$/, /^€\s?30[.,]00$/, /^€\s?40[.,]00$/];
const SUM_FACE = /^€\s?100[.,]75$/;

/** Eight amounts: 10 + 20 + … + 80 = 360, of which the first six make 210. Two different
 *  numbers, so WHICH rows were summed is something this file can tell apart. */
const EIGHT = [10, 20, 30, 40, 50, 60, 70, 80];
const EIGHT_SUM_FACE = /^€\s?360[.,]00$/;

/** No `question.totals` and no `total_rows`: the server cut nothing, so the figure has to come
 *  from these rows and from nothing else. The question stamp matches the config and the period,
 *  which is what makes the block an answer rather than a stale payload. */
function resolvedWith(amounts: number[]): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "kpi",
      datasource_key: "top_categories_by_spend",
      dataset: amounts.map((expense, i) => ({ category: `Category ${i + 1}`, expense })),
      question: {
        datasource_key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
        from_date: "2026-01-01",
        to_date: "2026-01-31",
        scope: null,
      },
    },
  ];
}

function renderDoc(resolved: ReportResolvedWidget[]) {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={resolved}
      templateName="Spending"
      templateDescription=""
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
    />,
  );
}

const text = (el: Element | null | undefined) => (el?.textContent ?? "").trim();

/** The kpi block's figure. A zero-node selector fails here rather than passing: the block has to
 *  have drawn its figure before anything can be checked against it. */
function headline(container: HTMLElement): HTMLElement {
  const el = container.querySelector<HTMLElement>(
    '.report-print-widget[data-widget-id="w1"] .report-block-shell p.num',
  );
  expect(el, "the kpi block drew its figure").not.toBeNull();
  return el!;
}

/** The one appendix entry for the one block. */
function appendixArticle(container: HTMLElement): HTMLElement {
  const articles = container.querySelectorAll<HTMLElement>("article.report-appendix-widget");
  expect(articles.length, "one answered block, one appendix entry").toBe(1);
  return articles[0]!;
}

/** Title, caption, total — the paragraphs of the entry's header in DOM order, which is the order
 *  the finisher scrapes and the document promises not to change. */
function headerParagraphs(article: HTMLElement): HTMLElement[] {
  const header = article.firstElementChild;
  expect(header, "the entry opens with its header").not.toBeNull();
  return Array.from(header!.querySelectorAll<HTMLElement>("p"));
}

describe("the appendix under a kpi block", () => {
  it("lists every row the figure was summed from, each amount in the figure's own face", () => {
    const { container, unmount } = renderDoc(resolvedWith(AMOUNTS));
    const figureEl = headline(container);
    const figure = text(figureEl);
    expect(figure, "the figure carries its currency and both decimals — the paper face").toMatch(
      SUM_FACE,
    );
    expect(figureEl, "in the money face the print stylesheet reads").toHaveClass("num");

    const article = appendixArticle(container);
    expect(article.querySelectorAll("tbody tr").length, "one row per row it was summed from").toBe(
      AMOUNTS.length,
    );
    const cells = Array.from(
      article.querySelectorAll<HTMLElement>('tbody td[data-numeric="true"]'),
    );
    expect(cells.length, "one amount per row").toBe(AMOUNTS.length);
    cells.forEach((td, i) => {
      expect(text(td), `row ${i + 1} prints the amount the figure counted`).toMatch(FACES[i]!);
      expect(td, `row ${i + 1} wears the money face`).toHaveClass("num");
    });

    const [, caption, total] = headerParagraphs(article);
    expect(text(caption).replace(/\D/g, ""), "the caption counts the rows it listed").toBe(
      String(AMOUNTS.length),
    );
    expect(total, "there is a total to check the column against").toBeDefined();
    expect(
      text(total).slice(-figure.length),
      "and that total is the headline figure, glyph for glyph",
    ).toBe(figure);
    expect(total, "in the same money face").toHaveClass("num");
    unmount();
  });

  it("prints the whole figure beside the rows, and counts every row it was handed", () => {
    /* MORE ROWS THAN THE ENTRY TABLES. The mailed appendix caps what it lists; what it must not do
       is sum the rows it happened to list. 360 is all eight, 210 the first six. */
    const { container, unmount } = renderDoc(resolvedWith(EIGHT));
    const figure = text(headline(container));
    expect(figure, "the headline is the whole dataset").toMatch(EIGHT_SUM_FACE);

    const article = appendixArticle(container);
    expect(
      article.querySelectorAll("tbody tr").length,
      "the entry tables something",
    ).toBeGreaterThan(0);

    const [, caption, total] = headerParagraphs(article);
    expect(
      text(caption).replace(/\D/g, ""),
      "eight rows were handed over, so the line says eight — however many the table shows",
    ).toBe(String(EIGHT.length));
    expect(
      text(total).slice(-figure.length),
      "the total beside the table is the headline, not a sum of the rows shown",
    ).toBe(figure);
    unmount();
  });
});
