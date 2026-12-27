/**
 * A printed table runs on across the page break, keeps its column heads, and never drops a row
 * in silence.
 *
 * THE DEFECT, AND WHY THE TWO HALVES ARE ONE PIECE. The table widget drew `rows.slice(0, 20)` and
 * said nothing about the rest — the shipped "Overspending categories" preset asks for every
 * category, so on a household with sixty of them forty vanished untraced. And no stylesheet in
 * the repo declared `thead { display: table-header-group }`, so a table that DID span a page
 * would lose its column heads on the second one.
 *
 * The silent cap was the only reason the second half was invisible: twenty rows always fit.
 * Repairing either one alone makes the report worse — lift the cap and the heads disappear, fix
 * the heads and nothing ever reaches a second page. So both are asserted here, in one test.
 *
 * The CSS half is read as source, the idiom `report-font.test.ts` established: `buildPrintCss()`
 * is what both PDF paths inject, and a rendering test in jsdom cannot see a page break.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";

const PRINT_CSS_SOURCE = readFileSync(join(process.cwd(), "src/lib/report-pdf-finish.ts"), "utf8");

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

function resolvedWith(
  rowCount: number,
  totalRows?: number,
  wholeExpense?: number,
): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "top_categories_by_spend",
      dataset: Array.from({ length: rowCount }, (_, i) => ({
        category: `Category ${i + 1}`,
        expense: -(i + 1) * 10,
      })),
      ...(totalRows === undefined ? {} : { total_rows: totalRows }),
      ...(wholeExpense === undefined
        ? {}
        : {
            question: {
              datasource_key: "top_categories_by_spend",
              dimensions: ["category"],
              metrics: ["expense"],
              filters: {},
              from_date: "2026-01-01",
              to_date: "2026-01-31",
              scope: null,
              totals: { expense: wholeExpense },
            },
          }),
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

function bodyRows(container: HTMLElement): NodeListOf<HTMLElement> {
  return container.querySelectorAll<HTMLElement>(".report-print-widget tbody tr");
}

describe("a printed table flows, and names what it did not print", () => {
  it("prints every row the payload holds", () => {
    const { container, unmount } = renderDoc(resolvedWith(67));
    expect(
      bodyRows(container).length,
      "the document drew fewer rows than it was given, and nothing on the page says so",
    ).toBe(67);
    unmount();
  });

  it("names the rows the datasource dropped before it ever reached the page", () => {
    // 67 rows arrived; the planner's row limit had already cut 47 away upstream.
    const { container, unmount } = renderDoc(resolvedWith(67, 114));
    const omitted = container.querySelector<HTMLElement>("[data-rows-omitted]");
    if (!omitted) throw new Error("no remainder element rendered");
    // The machine-readable count, so the assertion holds in all 22 languages and does not
    // re-encode the English wording.
    expect(omitted.getAttribute("data-rows-omitted")).toBe("47");
    expect(omitted.textContent).toMatch(/47/);
    unmount();
  });

  it("says how much money the dropped rows were, not only how many there were", () => {
    /* HER SECTION 5, in her own words: "19 overige tegenpartijen — € 30.017,82". A count tells a
       reader that something is missing; only the amount tells them whether it matters.

       THE PAGE CANNOT COMPUTE IT. The row limit cuts upstream, so everything here can add up is
       what it was already shown. The server measures the whole before it cuts and stamps it on the
       question; this asserts the subtraction that follows. Ten rows of -10..-100 sum to -550
       against a whole of -900, so the line has to name -350. */
    const { container, unmount } = renderDoc(resolvedWith(10, 24, -900));
    const omitted = container.querySelector<HTMLElement>("[data-rows-omitted]");
    if (!omitted) throw new Error("no remainder element rendered");

    expect(omitted.getAttribute("data-rows-omitted")).toBe("14");
    expect(omitted.textContent, "the count survives").toMatch(/14/);
    expect(omitted.textContent, "and the money it stands for is named").toMatch(/350/);
    unmount();
  });

  it("falls back to the bare count when the server sent no total", () => {
    /* The twin. An archived payload written before the totals existed carries none, and a line
       that invented a zero there would be worse than the count alone. */
    const { container, unmount } = renderDoc(resolvedWith(10, 24));
    const omitted = container.querySelector<HTMLElement>("[data-rows-omitted]");
    if (!omitted) throw new Error("no remainder element rendered");

    expect(omitted.getAttribute("data-rows-omitted")).toBe("14");
    expect(omitted.textContent, "no amount is claimed").not.toMatch(/€/);
    unmount();
  });

  it("says nothing when nothing was dropped", () => {
    // The other half. A remainder line that always renders is not a remainder line.
    const { container, unmount } = renderDoc(resolvedWith(12, 12));
    expect(container.querySelector("[data-rows-omitted]")).toBeNull();
    unmount();
  });

  it("says which column the remainder belongs to (#737, O1)", () => {
    /* The presets' tables carry two or three metric columns — `amount, transaction_count`;
       `budget, actual, variance` — and the line names the remainder of the FIRST. "the other
       14 — −€ 350,00" under three heads is a figure with no word saying whose it is. The head is
       read from the table rather than spelled here, so the assertion holds in every language. */
    const { container, unmount } = renderDoc(resolvedWith(10, 24, -900));
    const omitted = container.querySelector<HTMLElement>("[data-rows-omitted]");
    if (!omitted) throw new Error("no remainder element rendered");
    const head = container.querySelector<HTMLElement>('thead th[data-numeric="true"]');
    if (!head?.textContent) throw new Error("no metric column head rendered");
    /* THE HEAD'S WORD, NOT ITS MEASUREMENT. Since H4 (13 September) a figure column's head also
       carries the column's widest value on a zero-height, aria-hidden line — the reserve that
       keeps the column the same width on every sheet — and that figure is not the head's name. */
    const label = Array.from(head.childNodes)
      .filter(
        (node) => !(node instanceof HTMLElement && node.getAttribute("aria-hidden") === "true"),
      )
      .map((node) => node.textContent ?? "")
      .join("")
      .trim();
    if (!label) throw new Error("the metric column head has no label");

    expect(omitted.textContent, "the remainder carries its column's head").toContain(label);
    unmount();
  });

  it("declares a repeating header, on a widget that is allowed to break", () => {
    expect(
      PRINT_CSS_SOURCE,
      "without table-header-group a table that spans a page loses its column heads",
    ).toMatch(/thead\s*\{[^}]*display:\s*table-header-group/);
    // And the guard that makes it mean anything: a header group under a `break-inside: avoid`
    // ancestor is a rule that can never fire, because the widget never fragments.
    expect(
      PRINT_CSS_SOURCE,
      "the table widget must be allowed to fragment, or the repeating header is unreachable",
    ).toMatch(/\[data-widget-type="table"\][^{]*\{[^}]*break-inside:\s*auto/);
  });

  it("does not repeat the total row on every page — her §5 puts it on the continuation", () => {
    /* MEASURED on the mailed route, 13 September: as `table-footer-group` the tfoot printed the
       total at the foot of page 3 AND after the last rows on page 4. A table that ends twice. */
    expect(PRINT_CSS_SOURCE).not.toMatch(/tfoot\s*\{[^}]*display:\s*table-footer-group/);
    expect(PRINT_CSS_SOURCE).toMatch(/tfoot\s*\{[^}]*display:\s*table-row-group/);
  });

  it("keeps at least three rows on the continuation — her §5 'minimaal drie rijen na de breuk'", () => {
    /* orphans/widows count line boxes and never table rows, so in Chromium the only rule that can
       keep three rows after a break is a break-before: avoid on the last two body rows, and on the
       total so it never stands alone. Measured absent 13 September (#665 row 117). */
    expect(PRINT_CSS_SOURCE).toMatch(
      /tbody\s*>\s*tr:nth-last-child\(-n\+2\)[^{]*\{[^}]*break-before:\s*avoid/,
    );
    expect(PRINT_CSS_SOURCE, "a rule that can never fire on this markup").not.toMatch(
      /\b(orphans|widows)\s*:/,
    );
  });
});

/**
 * THE REMAINDER LINE ASKS THE SAME QUESTION EVERY CELL ABOVE IT ASKS.
 *
 * The cells go through `columnKind`; this line did not, and formatted with `formatEur`
 * unconditionally. A table whose first metric is a COUNT — which is the panel's own default on
 * `transaction_volume_trend`, and one click away on any merchant table — printed "the other 19 —
 * € 312,00", putting a price on how many transactions there were (#726, finding D).
 */
const COUNT_CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "top_merchants_by_volume",
        dimensions: ["merchant"],
        metrics: ["transaction_count"],
        filters: {},
      },
      style: { title: "Busiest merchants" },
    },
  ],
};

function renderCountTable(totals: Record<string, number> | undefined) {
  const resolved: ReportResolvedWidget[] = [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "top_merchants_by_volume",
      dataset: Array.from({ length: 6 }, (_, i) => ({
        merchant: `Merchant ${i + 1}`,
        transaction_count: 10 + i,
      })),
      total_rows: 25,
      ...(totals === undefined
        ? {}
        : {
            question: {
              datasource_key: "top_merchants_by_volume",
              dimensions: ["merchant"],
              metrics: ["transaction_count"],
              filters: {},
              from_date: "2026-01-01",
              to_date: "2026-01-31",
              scope: null,
              totals,
            },
          }),
    },
  ];
  return renderWithI18n(
    <ReportPrintDocument
      config={COUNT_CONFIG}
      resolvedWidgets={resolved}
      templateName="Busiest merchants"
      templateDescription=""
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
    />,
  );
}

describe("the named remainder is the kind of number its column holds", () => {
  it("prints a count of transactions as a count, not as money", () => {
    // Six merchants drawn summing to 75; 387 in the whole dataset. The remainder is 312 THINGS.
    const { container, unmount } = renderCountTable({ transaction_count: 387 });
    const omitted = container.querySelector<HTMLElement>("[data-rows-omitted]");
    if (!omitted) throw new Error("no remainder element rendered");

    expect(omitted.getAttribute("data-rows-omitted")).toBe("19");
    expect(omitted.textContent, "the remainder is stated").toMatch(/312/);
    expect(omitted.textContent, "and it is not priced").not.toMatch(/€/);
    unmount();
  });

  it("claims no remainder at all for a percentage, which has none", () => {
    /* Subtracting the drawn rows' percentages from the whole's percentage yields a number that is
       arithmetically fine and means nothing. The line falls back to its bare count. */
    const { container, unmount } = renderWithI18n(
      <ReportPrintDocument
        config={{
          layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
          widgets: [
            {
              id: "w1",
              type: "table",
              datasource: {
                key: "spending_trend_by_category",
                dimensions: ["category"],
                metrics: ["delta_pct"],
                filters: {},
              },
              style: { title: "Movers" },
            },
          ],
        }}
        resolvedWidgets={[
          {
            widget_id: "w1",
            widget_type: "table",
            datasource_key: "spending_trend_by_category",
            dataset: [{ category: "Rent", delta_pct: 12.5 }],
            total_rows: 9,
            question: {
              datasource_key: "spending_trend_by_category",
              dimensions: ["category"],
              metrics: ["delta_pct"],
              filters: {},
              from_date: "2026-01-01",
              to_date: "2026-01-31",
              scope: null,
              totals: { delta_pct: 210.0 },
            },
          },
        ]}
        templateName="Movers"
        templateDescription=""
        fromDate="2026-01-01"
        toDate="2026-01-31"
        generatedAt="2026-02-15T10:00:00"
      />,
    );
    const omitted = container.querySelector<HTMLElement>("[data-rows-omitted]");
    if (!omitted) throw new Error("no remainder element rendered");
    expect(omitted.getAttribute("data-rows-omitted")).toBe("8");
    expect(omitted.textContent, "no fabricated percentage").not.toMatch(/197|%/);
    unmount();
  });
});

/* LANDED: APPLY-788 repaired the sheet and turned this from `it.fails` into `it` (the #1116
   contract). The name stays so the history of these cases can be found. */
const untilApplyscript788 = it;

describe("the named remainder of a statement table leaves the statement's own totals out (#788 rule 41)", () => {
  untilApplyscript788(
    "subtracts the lines, not the lines plus the total that already added them",
    () => {
      /* THE SERVER'S HALF HELD: `_metric_totals` skips `kind === "total"` when it stamps the whole
       (#726, finding H), and the headline figure skips it too (`report-print-kpi-subtotal.test.tsx`).
       The remainder line did not: it summed every drawn row, totals included, so a statement whose
       three drawn rows were 250, 50 and a total of 300 read "shown 600" against a whole of 500 and
       named the other four rows as −100 — a negative remainder on a page where nothing is negative. */
      const config: ReportTemplateConfig = {
        layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
        widgets: [
          {
            id: "w1",
            type: "table",
            datasource: {
              key: "profit_loss",
              dimensions: ["label"],
              metrics: ["amount"],
              filters: {},
            },
            style: { title: "Profit and loss" },
          },
        ],
      };
      const widgets: ReportResolvedWidget[] = [
        {
          widget_id: "w1",
          widget_type: "table",
          datasource_key: "profit_loss",
          dataset: [
            { group: "income", kind: "line", label: "Salary", amount: 250 },
            { group: "income", kind: "line", label: "Refunds", amount: 50 },
            { group: "income", kind: "total", label: "Total income", amount: 300 },
          ],
          total_rows: 7,
          question: {
            datasource_key: "profit_loss",
            dimensions: ["label"],
            metrics: ["amount"],
            filters: {},
            from_date: "2026-01-01",
            to_date: "2026-01-31",
            scope: null,
            totals: { amount: 500 },
          },
        } as unknown as ReportResolvedWidget,
      ];
      const { container, unmount } = renderWithI18n(
        <ReportPrintDocument
          config={config}
          resolvedWidgets={widgets}
          templateName="Statement"
          templateDescription=""
          fromDate="2026-01-01"
          toDate="2026-01-31"
          generatedAt="2026-02-15T10:00:00"
        />,
      );
      const omitted = container.querySelector<HTMLElement>("[data-rows-omitted]");
      if (!omitted) throw new Error("no remainder element rendered");

      expect(omitted.getAttribute("data-rows-omitted")).toBe("4");
      expect(omitted.textContent, "500 − (250 + 50): the total row is not a line").toMatch(/200/);
      expect(omitted.textContent, "and never the negative of counting the total twice").not.toMatch(
        /100/,
      );
      unmount();
    },
  );
});
