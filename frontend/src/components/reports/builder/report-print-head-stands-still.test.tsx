/**
 * TOETS #104 — "kolomkoppen van een tabel bewegen niet bij paginabreuk" (her §5, second half:
 * "de bedragkolom reserveert de breedte van zijn grootste waarde … met uitlijnende cijfers is dat
 * vooraf te meten").
 *
 * A table that breaks over sheets reaches the renderer as one WINDOW per sheet — a resolved answer
 * with fewer rows in it — and a column sized off the rows in the window is a different column on
 * every sheet. Measured 13 September in the exported PDF (`e2e/report-chain.spec.ts`, H4): the
 * `Amount` head stood at x=405.6 on the first sheet, which held the seven-digit figure, and at
 * 317.9 on the two sheets after it. So the renderer reserves every figure column off the WHOLE
 * dataset when the canvas hands one over (`whole_dataset`), by putting the widest figure — formatted
 * as the cells format it, in the cells' own classes — into the column's head on a zero-height line.
 * jsdom cannot measure a column; the reservation's presence and its text are the measurement, and
 * the pixels are H4.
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
        key: "top_merchants_by_volume",
        dimensions: ["merchant"],
        metrics: ["amount", "transaction_count"],
      },
      style: { title: "Merchants" },
    },
  ],
} as unknown as ReportTemplateConfig;

const WHOLE = [
  {
    merchant: "Vereniging van Eigenaren Keizersgracht 12-125",
    amount: SEVEN_DIGITS,
    transaction_count: 12,
  },
  { merchant: "Merchant 60", amount: 70, transaction_count: 1 },
  { merchant: "Merchant 59", amount: 69, transaction_count: 1 },
];

function answer(resolved: Partial<ReportResolvedWidget>): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "top_merchants_by_volume",
      question: {
        datasource_key: "top_merchants_by_volume",
        dimensions: ["merchant"],
        metrics: ["amount", "transaction_count"],
        filters: {},
        from_date: "2026-09-01",
        to_date: "2026-09-13",
      },
      dataset: WHOLE,
      ...resolved,
    },
  ] as unknown as ReportResolvedWidget[];
}

function render(resolvedWidgets: ReportResolvedWidget[]) {
  renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={resolvedWidgets}
      templateName="Household report"
      templateDescription=""
      fromDate="2026-09-01"
      toDate="2026-09-13"
      generatedAt="2026-09-13T21:00:00"
    />,
  );
  const table = document.querySelector<HTMLElement>('[data-widget-id="w1"] table');
  if (!table) throw new Error("the table block did not render");
  return table;
}

const reservationIn = (head: Element | null) =>
  head?.querySelector('[aria-hidden="true"]')?.textContent?.trim() ?? null;

describe("TOETS #104 — a table's column heads do not move at a page break", () => {
  it("reserves a figure column off the WHOLE dataset when it draws a window of it", () => {
    // The second sheet's window: two small rows. The seven-digit figure is on another sheet.
    const table = render(answer({ dataset: WHOLE.slice(1), whole_dataset: WHOLE }));
    const heads = Array.from(table.querySelectorAll('thead th[data-numeric="true"]'));
    expect(heads.length, "two figure columns").toBe(2);
    const amountHead = heads[0] ?? null;
    const countHead = heads[1] ?? null;
    expect(
      reservationIn(amountHead),
      "the amount head carries the widest amount of the whole table, formatted as a cell is",
    ).toBe(formatEur(SEVEN_DIGITS, "exact"));
    expect(reservationIn(countHead), "the count head carries the widest count").toBe("12");
    const widest = formatEur(SEVEN_DIGITS, "exact");
    const body = Array.from(table.querySelectorAll("tbody td")).map((td) => td.textContent?.trim());
    expect(body, "the window still draws only its own rows").not.toContain(widest);
    // The reservation is a measurement, not a word: nothing a reader hears, nothing that takes
    // height on the sheet. Its class list is the cells' own, so it is exactly as wide as they are.
    const span = amountHead?.querySelector('[aria-hidden="true"]');
    expect(span?.className).toContain("h-0");
    expect(span?.className).toContain("num");
    expect(span?.className).toContain("tabular");
    expect(countHead?.querySelector('[aria-hidden="true"]')?.className).not.toContain("num");
  });

  it("reserves off its own rows when no window is in play", () => {
    const table = render(answer({}));
    const amountHead = table.querySelector('thead th[data-numeric="true"]');
    expect(reservationIn(amountHead)).toBe(formatEur(SEVEN_DIGITS, "exact"));
  });

  /* THE RESERVE IS NOT ENOUGH ON ITS OWN, and the chain measured why: auto table layout hands
     the table's slack out in proportion to each column's widest content, so the sheet holding
     the long merchant name laid its figure columns at a different x than the sheets after it
     (405.6 against 340.4, with the reserve in place). `width: 1px` on a figure head is the rule
     that makes the column exactly as wide as its widest content — the reserve — and no wider;
     the text column takes the rest, on every sheet alike. */
  it("shrinks every figure column to its reserve, so the text column takes the slack", () => {
    const table = render(answer({ dataset: WHOLE.slice(1), whole_dataset: WHOLE }));
    const heads = Array.from(table.querySelectorAll("thead th"));
    for (const head of heads) {
      const numeric = head.getAttribute("data-numeric") === "true";
      expect(head.className.split(/\s+/).includes("w-px"), `${head.textContent} shrinks`).toBe(
        numeric,
      );
    }
  });
});
