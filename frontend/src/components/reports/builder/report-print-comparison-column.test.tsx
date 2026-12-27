/**
 * Her G10: the comparison column on a printed statement carries its sign as text and no colour —
 * "geen groen of rood in die kolom".
 *
 * A minus on an expense line is good news and a minus on an income line is bad, so an
 * income/expense ink on this column would have to know which of the two it is looking at; on
 * paper a green minus is a riddle with no way to ask. The sign carries the direction and the ink
 * stays neutral — while the amount beside it may still be painted.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";

/** A plus, or the U+2212 MINUS every signed figure on the sheet uses — never the hyphen. */
const SIGN_FIRST = /^[+−]/;
const INK = /\btext-(income|expense)\b/;

/**
 * The `profit_loss` shape `report_planner.py` emits: a line, its previous, and the delta between
 * them. Two rises, two falls and a result, so every comparison cell has a sign to carry.
 */
const STATEMENT_ROWS = [
  { group: "income", kind: "line", label: "Salary", amount: 4000, previous: 3800, delta_pct: 5.3 },
  {
    group: "income",
    kind: "total",
    label: "Total income",
    amount: 4000,
    previous: 3800,
    delta_pct: 5.3,
  },
  {
    group: "expense",
    kind: "line",
    label: "Groceries",
    amount: 550,
    previous: 605,
    delta_pct: -9.1,
  },
  {
    group: "expense",
    kind: "total",
    label: "Total expenses",
    amount: 1950,
    previous: 2100,
    delta_pct: -7.1,
  },
  {
    group: "result",
    kind: "total",
    label: "Net result",
    amount: 2050,
    previous: 1700,
    delta_pct: 20.6,
  },
];

/** Each row's label and what its comparison cell must read: the sign first, as text. */
const EXPECTED: ReadonlyArray<readonly [label: string, reads: string]> = [
  ["Salary", "+5.3%"],
  ["Total income", "+5.3%"],
  ["Groceries", "−9.1%"],
  ["Total expenses", "−7.1%"],
  ["Net result", "+21%"],
];

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "s1", x: 0, y: 0, w: 12, h: 4 }],
  widgets: [
    {
      id: "s1",
      type: "statement",
      datasource: {
        key: "profit_loss",
        dimensions: ["line"],
        metrics: ["amount", "previous", "delta_pct"],
        filters: {},
      },
      style: { title: "Result" },
    },
  ],
};

const RESOLVED: ReportResolvedWidget[] = [
  {
    widget_id: "s1",
    widget_type: "statement",
    datasource_key: "profit_loss",
    dataset: STATEMENT_ROWS,
  },
];

function renderStatement() {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={RESOLVED}
      templateName="Result"
      templateDescription="August against July"
      fromDate="2026-08-01"
      toDate="2026-08-31"
      generatedAt="2026-09-01T08:00:00"
    />,
  );
}

function compareCell(container: HTMLElement, label: string): HTMLElement {
  const cell = container.querySelector<HTMLElement>(
    `[data-statement-label="${label}"] [data-statement-compare]`,
  );
  if (!cell) throw new Error(`no comparison cell rendered for ${label}`);
  return cell;
}

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === "undefined") {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
});

describe("the comparison column on a printed statement", () => {
  it("leads every figure with its sign, written as text", () => {
    const { container } = renderStatement();
    // INSTRUMENT: the column was drawn at all, once per row. A rule about the cells of a column
    // nobody drew would hold of nothing.
    expect(container.querySelectorAll("[data-statement-compare]")).toHaveLength(EXPECTED.length);
    for (const [label, reads] of EXPECTED) {
      const text = compareCell(container, label).textContent ?? "";
      expect(text.charAt(0), `${label} reads "${text}" — no sign in front`).toMatch(SIGN_FIRST);
      // The whole cell, so the sign is read beside the figure it belongs to.
      expect(text, `${label} reads "${text}"`).toBe(reads);
    }
  });

  it("gives no comparison cell the income or expense ink, while the amount beside it may", () => {
    const { container } = renderStatement();
    for (const [label] of EXPECTED) {
      const cell = compareCell(container, label);
      expect(cell.className, `${label} colours its comparison`).not.toMatch(INK);
    }
    // INSTRUMENT: these are the ink classes this sheet uses. The result row's own amount is
    // painted with one, so a renamed class cannot make the loop above pass over coloured cells.
    const resultAmount = container.querySelector<HTMLElement>(
      '[data-statement-label="Net result"] [data-statement-amount]',
    );
    expect(resultAmount?.className, "the result amount carries the ink").toMatch(/\btext-income\b/);
  });
});
