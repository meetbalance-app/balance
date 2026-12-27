/**
 * Money in the printed report is money: one formatter, a currency, two decimals — and a colour
 * that says what the figure means rather than which side of zero it fell on.
 *
 * MEASURED ON A REAL EXPORT, not supposed. An eight-page PDF built from the shipped "Household
 * cashflow" preset over twelve months carried the euro sign on SEVEN amounts and on none of the
 * other two hundred; nine of them printed one decimal in a money column (`17.023,6` directly under
 * `4.196,58`); and the year template's "Expense run-rate" printed `€ 3.415` in the INCOME ink,
 * because every expense datasource returns a magnitude and a magnitude is never negative.
 *
 * All four symptoms are one cause: a second money formatter — a bare `Intl.NumberFormat` with no
 * currency and no minimum — plus a colour rule that read the sign instead of the column.
 *
 * The count column is asserted in the same test as the amount, deliberately: "everything gets a
 * euro sign" is as wrong as "nothing does", and a test that only looked at the amounts would pass
 * on a document that priced its transaction counts.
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

function documentOf(type: "table" | "kpi" | "custom_kpi", metrics: string[]): ReportTemplateConfig {
  return {
    layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
    widgets: [
      {
        id: "w1",
        type,
        datasource: {
          key: "top_categories_by_spend",
          dimensions: ["category"],
          metrics,
          filters: {},
        },
        style: { title: "Spending" },
      },
    ],
  };
}

function resolved(dataset: Record<string, unknown>[], metrics: string[]): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "top_categories_by_spend",
      dataset,
      question: {
        datasource_key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics,
        filters: {},
        from_date: "2026-01-01",
        to_date: "2026-01-31",
        scope: null,
      },
    } as unknown as ReportResolvedWidget,
  ];
}

function render(config: ReportTemplateConfig, widgets: ReportResolvedWidget[]) {
  return renderWithI18n(
    <ReportPrintDocument
      config={config}
      resolvedWidgets={widgets}
      templateName="Spending"
      templateDescription=""
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-01-31T12:00:00Z"
    />,
  );
}

/** The cells a reader compares down a column, in the widget's own table.
 *
 *  THE FIRST TABLE, because the document draws each widget twice: once as the block and once as a
 *  row of the data appendix. A selector over the whole document returned four cells for a
 *  one-row dataset and the count assertion caught it — which is the appendix doing its job. */
function cells(): string[] {
  const table = document.querySelector("table");
  return Array.from(table?.querySelectorAll('td[data-numeric="true"]') ?? []).map((td) =>
    (td.textContent ?? "").trim(),
  );
}

describe("an amount in the printed report", () => {
  it("carries its currency and two decimals, and a count carries neither", () => {
    const metrics = ["expense", "transaction_count"];
    const view = render(
      documentOf("table", metrics),
      resolved([{ category: "Rent", expense: 17023.6, transaction_count: 12 }], metrics),
    );

    const printed = cells();
    expect(printed.length, "the row renders both numeric columns").toBe(2);
    const [amount, count] = printed;

    expect(amount, "an amount says which currency it is").toContain("€");
    expect(
      amount,
      "and it prints both decimals — a money column with a ragged tail cannot be read down",
    ).toMatch(/\d[.,]\d\d$/);
    expect(count, "a count of transactions is not a price").not.toContain("€");
    expect(count, "and it has no decimals to lose").toMatch(/^\d+$/);
    view.unmount();
  });
});

describe("the colour of a figure", () => {
  it("says what the column means, not which side of zero the value fell on", () => {
    const view = render(
      documentOf("kpi", ["expense"]),
      resolved([{ category: "Rent", expense: 3415.37 }], ["expense"]),
    );

    /* THE HEADLINE FIGURE. Expense datasources return magnitudes, so `value >= 0` was true for
       every expense ever drawn and the run-rate of a household's spending was painted in the ink
       that means money coming in. */
    const headline = Array.from(document.querySelectorAll("p, span")).find((el) =>
      /3[.,]415/.test(el.textContent ?? ""),
    );
    expect(headline, "the figure must be on the page at all").toBeTruthy();
    expect(headline?.className ?? "", "an expense is never drawn in the income ink").not.toContain(
      "text-income",
    );
    expect(
      headline?.className ?? "",
      "and not in the expense ink either — a one-directional figure takes no colour (her F5)",
    ).not.toContain("text-expense");
    view.unmount();
  });

  it("takes no ink in a column where every row goes out — red there is noise (her F5, R11)", () => {
    const view = render(
      documentOf("table", ["expense"]),
      resolved(
        [
          { category: "Rent", expense: 1840 },
          { category: "Groceries", expense: 412.5 },
        ],
        ["expense"],
      ),
    );
    const table = document.querySelector("table");
    const cells = Array.from(table?.querySelectorAll('td[data-numeric="true"]') ?? []);
    expect(cells.length, "both expense cells render").toBe(2);
    for (const td of cells) {
      expect(
        td.className,
        "an expense column carries the head's direction, not a colour",
      ).not.toMatch(/text-(expense|income)/);
    }
    view.unmount();
  });
});

/* ── What kind of number a column holds ─────────────────────────────────────────────────────────
 *
 * These four were invariants with NOTHING holding them, found by a sweep of what the report
 * surface claims about its numbers. Money is the DEFAULT notation, so the only lists that have to be right are the
 * lists of columns that are NOT money — and one of them was wrong: `utilization_pct` was absent
 * from `RATIO_COLUMNS`, so a budget's utilisation printed as euros. `scripts/check_paired_sets.py`
 * now sweeps the planner for the `_pct` suffix; this asserts what the reader actually sees. */
describe("the notation a column gets", () => {
  it("prints a percentage as a percentage and a count without a currency", () => {
    const metrics = ["utilization_pct", "transaction_count"];
    const view = render(
      documentOf("table", metrics),
      resolved([{ category: "Groceries", utilization_pct: 87.4, transaction_count: 31 }], metrics),
    );

    const [utilization, count] = cells();
    expect(
      utilization,
      "a utilisation is already a percentage — a euro sign prices a ratio",
    ).not.toContain("€");
    expect(utilization, "and it says which unit it is").toContain("%");
    expect(count, "a count of transactions is not a price").not.toContain("€");
    view.unmount();
  });

  it("gives a formula's whole number no decimals and its fractional one two", () => {
    /* `transactions` is a COUNT carried as a float, because every formula variable is. Whole it is
       "how many"; fractional it is a ratio the reader compares, and it keeps both places. */
    const metrics = ["transactions"];
    const whole = render(
      documentOf("table", metrics),
      resolved([{ category: "Rent", transactions: 12 }], metrics),
    );
    expect(cells()[0], "a whole formula variable is a count").toMatch(/^\d+$/);
    whole.unmount();

    const fraction = render(
      documentOf("table", metrics),
      resolved([{ category: "Rent", transactions: 12.5 }], metrics),
    );
    expect(cells()[0], "a fractional one is a ratio, and keeps both places").toMatch(/\d[.,]\d\d$/);
    expect(cells()[0], "and it is still not money").not.toContain("€");
    fraction.unmount();
  });
});

/** The blocks, WITHOUT the data appendix.
 *
 *  The appendix prints every delivered row verbatim — that is its job — so a refusal assertion
 *  over `document.body` reads the rows the headline refused to add and fails on its own fixture.
 *  Measured: the KPI printed "Expense —" correctly while the appendix two sections down printed
 *  "Rent € 1.200,00", which is the appendix being right, not the headline being wrong. */
function blocksText(): string {
  const clone = document.body.cloneNode(true) as HTMLElement;
  clone.querySelectorAll(".report-print-appendix").forEach((el) => el.remove());
  return clone.textContent ?? "";
}

/* ── The headline figure ────────────────────────────────────────────────────────────────────────
 *
 * Entries 27/61, 28/62 and 29, all held by NOTHING on the client. The first two are the same
 * `?? 0` doing two different jobs: for a STOCK metric it substituted a reading, for a flow it
 * dropped a row out of a sum while the row still counted in any average built on top. */
describe("a headline figure", () => {
  it("reads a balance at the end of the period rather than summing the readings", () => {
    const metrics = ["net_worth"];
    const view = render(
      documentOf("kpi", metrics),
      resolved(
        [
          { month: "2026-01", net_worth: 100000 },
          { month: "2026-02", net_worth: 110000 },
          { month: "2026-03", net_worth: 120000 },
        ],
        metrics,
      ),
    );

    const text = blocksText();
    expect(text, "the headline is the latest reading").toMatch(/120[.,]000/);
    expect(
      text,
      "a net worth is never the sum of its snapshots — 330.000 would be three months of the same money",
    ).not.toMatch(/330[.,]000/);
    view.unmount();
  });

  it("refuses entirely when one row could not be measured", () => {
    const metrics = ["expense"];
    const view = render(
      documentOf("kpi", metrics),
      resolved(
        [
          { category: "Rent", expense: 1200 },
          { category: "Travel", expense: null },
        ],
        metrics,
      ),
    );

    const text = blocksText();
    expect(
      text,
      "a sum with a hole is a hole — 1.200 would be the total of the rows that happened to convert",
    ).not.toMatch(/1[.,]200/);
    expect(text, "and the document says so, rather than printing a zero").toContain("—");
    view.unmount();
  });

  it("prints a bar's unmeasured row as her mark in the ledger, never as zero (#788 rule 26)", () => {
    /* One row could not be converted. The block prints NOT_MEASURED and F13's line under it;
       nowhere on the block does a "0,00" stand in for the gap — which is what a recharts tooltip
       handed a null used to print. */
    const config: ReportTemplateConfig = {
      layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
      widgets: [
        {
          id: "w1",
          type: "bar",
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
    const view = render(
      config,
      resolved(
        [
          { category: "Rent", expense: 220 },
          { category: "Travel", expense: null },
        ],
        ["expense"],
      ),
    );

    const text = blocksText();
    expect(text, "the gap is her mark").toContain("—");
    // F13's own line ends "Zero is a measurement and reads €0.00" — that sentence is allowed; a
    // zero as a FIGURE is not, so the check reads the block's text with the line taken out.
    const figures = text.replace(/— means: not measured\..*$/, "");
    expect(figures, "and never a zero standing in for it").not.toMatch(/0[.,]00/);
    /* A series with a hole is a hole (F13): the measured row's 220 is not presented as the
       block's answer either — that would be the total of the rows that happened to convert. */
    expect(text).not.toMatch(/220/);
    expect(text).toContain("not measured");
    view.unmount();
  });

  it("prints the whole answer, never an abbreviation of it", () => {
    const metrics = ["expense"];
    const view = render(
      documentOf("kpi", metrics),
      resolved([{ category: "Rent", expense: 55231.4 }], metrics),
    );

    const text = blocksText();
    expect(text, "an answer is the figure, not a rounding of it").toMatch(/55[.,]231/);
    expect(text, "`ABBREVIATE_FROM` belongs to a glanced-at tile, not to an answer").not.toMatch(
      /55[.,]2\s*K/i,
    );
    view.unmount();
  });

  it("prints a count of transactions as a count, not as a price (#737, O2)", () => {
    /* The cells and the remainder line under a table ask `columnKind`; the headline did not, and
       went to the money formatter unconditionally — so a kerncijfer on `transaction_count` said
       "€ 312" about how many there were, and "Average: € 156,00 per row" under it. */
    const metrics = ["transaction_count"];
    const view = render(
      documentOf("kpi", metrics),
      resolved(
        [
          { category: "Rent", transaction_count: 200 },
          { category: "Travel", transaction_count: 112 },
        ],
        metrics,
      ),
    );

    const tile = document.querySelector(".report-block-shell")?.textContent ?? "";
    expect(tile, "the count is the headline").toMatch(/312/);
    expect(tile, "and neither it nor the average under it is priced").not.toContain("€");
    view.unmount();
  });

  it("prints a share as a percentage, which already carries its unit", () => {
    const metrics = ["utilization_pct"];
    const view = render(
      documentOf("kpi", metrics),
      resolved([{ category: "Groceries", utilization_pct: 87.4 }], metrics),
    );

    const tile = document.querySelector(".report-block-shell")?.textContent ?? "";
    expect(tile, "a utilisation says which unit it is").toContain("%");
    expect(tile, "and a euro sign would price a ratio").not.toContain("€");
    view.unmount();
  });
});

/* ── The figure of a custom headline ─────────────────────────────────────────────────────────────
 *
 * Her F10: a figure carries `num` — the serif, tabular digits, and the weight that lives on the
 * token (globals.css `.num`: no amount at 500 or higher, anywhere). The plain kerncijfer had it;
 * the custom one printed its figure in the sans at 700, and `report-pdf-finish.ts` hands only
 * `.num` to the serif, so the two headline blocks left the house in two typefaces. */
describe("the figure of a custom headline", () => {
  const FIGURE = /1[.,]234/;
  /* The `<p>` that prints the figure — found by its text, not its position, so the assertion
     does not depend on the order of label, figure and caption inside the block. */
  function figureOf(): HTMLElement {
    const figure = Array.from(
      document.querySelectorAll<HTMLElement>(".report-print-widget .report-block-shell p"),
    ).find((p) => FIGURE.test(p.textContent ?? ""));
    if (!figure) throw new Error("the block printed no figure");
    return figure;
  }
  /* The size rung alone: the ink class differs between the two blocks by design. */
  const sizeOf = (el: HTMLElement) =>
    el.className.split(/\s+/).find((c) => /^text-(?:xs|sm|base|lg|\dxl|\[[^\]]+\])$/.test(c));

  it("carries `num`, no weight utility, and the plain headline's size (her F10)", () => {
    const metrics = ["expense"];
    const rows = [{ category: "Rent", expense: 1234.5 }];

    const custom = render(documentOf("custom_kpi", metrics), resolved(rows, metrics));
    const customFigure = figureOf();
    expect(customFigure.classList.contains("num"), "the serif and the weight token").toBe(true);
    expect(customFigure.classList.contains("tabular-nums"), "tabular digits").toBe(true);
    expect(customFigure.className, "no amount at 500 or higher, anywhere").not.toMatch(
      /\bfont-(?:bold|semibold|medium)\b/,
    );
    const customSize = sizeOf(customFigure);
    custom.unmount();

    const plain = render(documentOf("kpi", metrics), resolved(rows, metrics));
    expect(sizeOf(figureOf()), "one size for a headline, whichever block prints it").toBe(
      customSize,
    );
    plain.unmount();
  });
});

describe("the glyph carries the direction the ink claims (her papier-teken §1)", () => {
  it("spells a rise in a two-way column with a plus, in the cell that takes the income ink", () => {
    /* "Een bedrag dat twee kanten op kan, draagt op papier zijn teken als tekst — altijd." A net
       column is coloured by its sign, and a positive net printed green with no glyph — on a
       photocopy, or to a red/green colourblind reader, the direction was gone. */
    const view = render(
      documentOf("table", ["net"]),
      resolved(
        [
          { category: "Salary", net: 1105 },
          { category: "Rent", net: -840 },
        ],
        ["net"],
      ),
    );
    const table = document.querySelector("table");
    const rows = Array.from(table?.querySelectorAll('td[data-numeric="true"]') ?? []);
    expect(rows.length, "both net cells render").toBe(2);
    expect(rows[0]!.className).toContain("text-income");
    expect(rows[0]!.textContent?.trim(), "the ink is never the only channel").toMatch(/^[+]/);
    expect(rows[1]!.className).toContain("text-expense");
    expect(rows[1]!.textContent?.trim()).toMatch(/^−/);
    view.unmount();
  });

  it("puts the same plus on a headline figure that takes the ink", () => {
    const view = render(
      documentOf("kpi", ["net"]),
      resolved([{ category: "All", net: 1105 }], ["net"]),
    );
    const headline = document.querySelector("p.text-2xl");
    expect(headline?.className ?? "").toContain("text-income");
    expect(headline?.textContent?.trim() ?? "").toMatch(/^[+]/);
    view.unmount();
  });

  it("colours a custom figure on 'auto' by its column, and spells the direction it colours", () => {
    /* `value >= 0` painted every custom tile green, a spending total included — the defect the
       table cells shed on 13 September. Auto now reads the column, like every other figure. */
    const custom = (metric: string): ReportTemplateConfig => ({
      layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
      widgets: [
        {
          id: "w1",
          type: "custom_kpi",
          datasource: {
            key: "top_categories_by_spend",
            dimensions: ["category"],
            metrics: [metric],
            filters: {},
          },
          style: { title: "Figure" },
        },
      ],
    });
    const rise = render(custom("net"), resolved([{ category: "All", net: 1105 }], ["net"]));
    const figure = document.querySelector("p.text-2xl");
    expect(figure?.className ?? "").toContain("text-income");
    expect(figure?.textContent?.trim() ?? "").toMatch(/^[+]/);
    rise.unmount();

    const spend = render(
      custom("expense"),
      resolved([{ category: "Rent", expense: 3415 }], ["expense"]),
    );
    const magnitude = document.querySelector("p.text-2xl");
    expect(magnitude?.className ?? "", "a one-way figure takes no colour").not.toMatch(
      /text-(income|expense)/,
    );
    expect(magnitude?.textContent?.trim() ?? "", "and no glyph").not.toMatch(/^[+−]/);
    spend.unmount();
  });
});

/* LANDED: APPLY-788 repaired the sheet and turned this from `it.fails` into `it` (the #1116
   contract). The name stays so the history of these cases can be found. */
const untilApplyscript788 = it;

describe("how many times a charge was seen (#788 rule 67)", () => {
  untilApplyscript788(
    "prints `occurrences` as a count, beside a monthly amount that keeps its euro",
    () => {
      /* `_dataset_recurring` emits `occurrences` for the fixed-charges and subscriptions blocks, and
       two shipped templates draw it in a table. It stood in no count list — not in the planner's
       `_INTEGER_METRICS`, not in `BACKEND_INTEGER_METRICS` here — so the page priced it: a charge
       seen fourteen times printed as € 14,00 under the head "Occurrences". */
      const metrics = ["monthly_equivalent", "occurrences"];
      const view = render(
        documentOf("table", metrics),
        resolved([{ category: "Streaming", monthly_equivalent: 12.99, occurrences: 14 }], metrics),
      );

      const printed = cells();
      expect(printed.length, "the row renders both numeric columns").toBe(2);
      const [amount, seen] = printed;

      expect(amount, "the monthly equivalent is money").toContain("€");
      expect(seen, "a count of sightings is not a price").not.toContain("€");
      expect(seen, "and it is the whole number it was").toBe("14");
      view.unmount();
    },
  );
});
