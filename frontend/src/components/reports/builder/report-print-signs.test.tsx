import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";

// The glyphs a printed statement uses for a negative amount and for one it could not measure.
//
// Two rules the rest of the app already follows and the report did not. The sign glyph is U+2212
// MINUS, never U+002D HYPHEN: only U+2212 is drawn to the digit width, so a mixed glyph breaks a
// tabular column (design-system.md, "The sign rule"). And a figure the backend refused to measure
// prints the em-dash — `report_planner.py` keeps a statement line with `amount: None` on purpose,
// so that a statement whose lines do not add up to its own total says why on the page.
//
// Both were broken here in the same way: the builder formatted amounts with a bare
// `Intl.NumberFormat`, which emits U+002D for nl/en/de and U+2212 for sv/fi, and which cannot
// express absence — so its caller coerced the refusal to a zero before it ever reached the
// formatter, and the zero was then tinted green.

const HYPHEN_MINUS = "-";
const TRUE_MINUS = "−";
const EM_DASH = "—";

// The shapes `report_planner.py` actually emits: `_statement_row(group, kind, label, amount,
// previous, signed=…)`. `cashflow_statement` signs its line rows; `profit_loss` writes a
// `("result", "line", label, None, 0.0)` row for a category whose currency has no rate.
const STATEMENT_DATASET = [
  { group: "operating", kind: "line", label: "Salary", amount: 2500, previous: 0, signed: true },
  { group: "operating", kind: "line", label: "Groceries", amount: -120, previous: 0, signed: true },
  {
    group: "operating",
    kind: "total",
    label: "Net operating cash flow",
    amount: 2380,
    previous: 0,
    signed: true,
  },
  {
    group: "result",
    kind: "line",
    label: "Unmeasurable",
    amount: null,
    previous: 0,
    signed: false,
  },
  {
    group: "result",
    kind: "total",
    label: "Net cash flow",
    amount: -1580,
    previous: 0,
    signed: true,
  },
];

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "s1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "s1",
      type: "statement",
      datasource: {
        key: "cashflow_statement",
        dimensions: [],
        metrics: [],
        filters: {},
      },
      style: { title: "Cashflow statement" },
    },
  ],
};

const RESOLVED: ReportResolvedWidget[] = [
  {
    widget_id: "s1",
    widget_type: "statement",
    datasource_key: "cashflow_statement",
    dataset: STATEMENT_DATASET,
  },
];

function renderStatement(dataset: Record<string, unknown>[] = STATEMENT_DATASET) {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={[{ ...RESOLVED[0]!, dataset }]}
      templateName="Cashflow"
      templateDescription="Where the money moved"
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
    />,
  );
}

function amountOf(container: HTMLElement, group: string, kind: string): HTMLElement {
  const el = container.querySelector<HTMLElement>(
    `[data-statement-group="${group}"][data-statement-kind="${kind}"] [data-statement-amount]`,
  );
  if (!el) throw new Error(`no ${group}/${kind} amount rendered`);
  return el;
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

describe("printed statement — the glyph and the refusal", () => {
  it("writes a negative amount with U+2212, never the hyphen", () => {
    const { container } = renderStatement();
    const result = amountOf(container, "result", "total");
    expect(result.textContent).toContain(TRUE_MINUS);
    expect(result.textContent).not.toContain(HYPHEN_MINUS);
  });

  it("uses the same glyph on every line row as on the result row", () => {
    const { container } = renderStatement();
    // Not "the line row is sign-free" — that is a separate, open question about which statements
    // are one-directional. This asserts only that whatever sign a line row carries is the same
    // glyph the result row carries, because a column that mixes them cannot align.
    //
    // Read EVERY line row, not the first. The first one here is an inflow, so a `querySelector`
    // would have asserted the absence of a hyphen on a number that has no sign to begin with —
    // an assertion that passes without the defect ever being looked at.
    const lines = container.querySelectorAll<HTMLElement>(
      '[data-statement-kind="line"] [data-statement-amount]',
    );
    expect(lines.length).toBeGreaterThan(1);
    for (const line of lines) {
      const label = line.closest("[data-statement-label]")?.getAttribute("data-statement-label");
      expect(line.textContent, `${label ?? "row"} carries a hyphen`).not.toContain(HYPHEN_MINUS);
    }
  });

  it("prints the em-dash for a refused amount and gives it no direction", () => {
    const { container } = renderStatement();
    const refused = amountOf(container, "result", "line");
    // `?? 0` turned this into a measured zero, and `0 >= 0` then tinted it with income ink:
    // a currency the app could not convert printed as a green nought.
    expect(refused.textContent).toBe(EM_DASH);
    expect(refused.className).not.toMatch(/text-(income|expense)/);
  });
});

describe("printed statement — the glyph carries the direction (her papier-teken §1)", () => {
  it("spells a signed rise with a plus, in the ink it takes", () => {
    /* "Een bedrag dat twee kanten op kan, draagt op papier zijn teken als tekst — altijd." The
       operating total is signed and positive: it took the income ink and printed no glyph, so on
       a photocopy the direction was gone. */
    const { container } = renderStatement();
    const operating = amountOf(container, "operating", "total");
    expect(operating.className).toContain("text-income");
    expect(operating.textContent).toMatch(/^[+]/);
  });

  it("gives the result its plus in a statement that signs nothing else, and no line a plus", () => {
    /* Her §4: in a classic statement the sign stands at the result alone — the lines are
       magnitudes under their own head (rule B) and take neither ink nor glyph. */
    const { container } = renderStatement([
      { group: "income", kind: "line", label: "Salary", amount: 2500, previous: 0, signed: false },
      { group: "expense", kind: "line", label: "Rent", amount: 900, previous: 0, signed: false },
      { group: "result", kind: "total", label: "Net result", amount: 1600, previous: 0 },
    ]);
    expect(amountOf(container, "result", "total").textContent).toMatch(/^[+]/);
    expect(amountOf(container, "income", "line").textContent).not.toMatch(/^[+]/);
    expect(amountOf(container, "income", "line").className).not.toMatch(/text-(income|expense)/);
  });
});
