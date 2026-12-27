/**
 * Her section 20, and the rule that decides what may be in that panel at all:
 *
 *   "Alles in de inspecteur verandert het papier — er is geen instelling die alleen het scherm raakt."
 *
 * So the acceptance is not "the field exists". It is: WITH the field off and ON, the printed
 * document is different, measured on the sheet. A control that fails this test is the one thing her
 * section forbids, and it is why the fields that could not honestly be honoured were logged instead
 * of drawn — "Sorteren op" (the row limit is applied by the planner, so a sort here reorders
 * somebody else's slice) and the whole Stroom set (all three change how the flow is BUILT).
 *
 * THE TOTAL LINE HAS ITS OWN ASSERTION, and it is the sharpest one here: the drawn rows deliberately
 * do NOT add up to the stamped total, so a total computed from the page would be visibly wrong. It
 * reads `question.totals`, which the planner measures on the whole dataset before the row limit
 * cuts it — the same stamp that already refuses a stock metric and a population with a hole in it.
 *
 * THE THREE SETS THIS FILE ONCE SAID WERE OWED ARE BUILT (1 September). The header used to record
 * them as "logged instead of drawn", and that sentence had already stopped being true of the code
 * under it — the exact way a comment becomes a source. What changed the answer was measuring rather
 * than reasoning: the flow's caps turned out to live in the RENDERER (`PAPER_FLOW_COLUMNS`,
 * `PAPER_FLOW_SOURCES`, two `slice(0, 5)` legends), so all three of her Stroom settings do change
 * the drawing and nothing else; and `Sorteren op` moved to the planner, one statement above the
 * cut, which is the only place it can answer the question the reader asked.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

function sheet(widget: ReportTemplateWidget, resolved: ReportResolvedWidget) {
  const config: ReportTemplateConfig = {
    layout: [{ widgetId: widget.id, x: 0, y: 0, w: 12, h: 4 }],
    widgets: [widget],
  };
  return renderWithI18n(
    <ReportPrintDocument
      config={config}
      resolvedWidgets={[resolved]}
      templateName="Counterparties"
      templateDescription="August"
      fromDate="2026-08-01"
      toDate="2026-08-31"
      generatedAt="2026-09-01T08:00:00"
    />,
  );
}

/** Six of twenty-five counterparties. The drawn rows come to 900; all twenty-five came to 4200. */
const TABLE_ROWS = [
  { merchant: "Albert Heijn", amount: 400, transaction_count: 12 },
  { merchant: "NS", amount: 300, transaction_count: 9 },
  { merchant: "Bol", amount: 200, transaction_count: 4 },
];

function tableWidget(style: Record<string, unknown>): ReportTemplateWidget {
  return {
    id: "w1",
    type: "table",
    datasource: {
      key: "top_merchants_by_volume",
      dimensions: ["merchant"],
      metrics: ["amount", "transaction_count"],
      filters: {},
    },
    style: { title: "Counterparties", ...style },
  };
}

const TABLE_ANSWER: ReportResolvedWidget = {
  widget_id: "w1",
  widget_type: "table",
  datasource_key: "top_merchants_by_volume",
  total_rows: 25,
  question: {
    datasource_key: "top_merchants_by_volume",
    dimensions: ["merchant"],
    metrics: ["amount", "transaction_count"],
    filters: {},
    from_date: "2026-08-01",
    to_date: "2026-08-31",
    totals: { amount: 4200 },
  },
  dataset: TABLE_ROWS,
};

describe("the table's total line", () => {
  it("is absent until the reader asks for it", () => {
    const { container } = sheet(tableWidget({}), TABLE_ANSWER);
    expect(container.querySelector("[data-table-total]")).toBeNull();
  });

  it("totals the whole dataset, not the rows that fitted", () => {
    /* THE ROWS ON THE PAGE COME TO 900. Twenty-five counterparties came to 4200, and that is what
       a line saying "Total" has to mean — the row limit cut upstream, so the page can only add up
       what it was handed. */
    const { container } = sheet(tableWidget({ totalRow: true }), TABLE_ANSWER);
    const row = container.querySelector("[data-table-total]");
    expect(row).not.toBeNull();
    expect(row?.textContent).toContain("4,200");
    expect(row?.textContent).not.toContain("900.00");
  });

  it("prints the not-measured mark for a column the stamp does not carry", () => {
    /* `transaction_count` has no stamped total here. A blank cell in a total row reads as zero,
       which is a measurement nobody made. */
    const { container } = sheet(tableWidget({ totalRow: true }), TABLE_ANSWER);
    const cells = [...(container.querySelectorAll("[data-table-total] td") ?? [])];
    expect(cells.at(-1)?.textContent).toBe("—");
  });
});

const PIE_ROWS = [
  { category: "Housing", amount: 1200 },
  { category: "Food", amount: 600 },
  { category: "Transport", amount: 300 },
  { category: "Leisure", amount: 200 },
  { category: "Health", amount: 100 },
  { category: "Other bits", amount: 50 },
  { category: "Gifts", amount: 40 },
  { category: "Books", amount: 10 },
];

function pieWidget(style: Record<string, unknown>): ReportTemplateWidget {
  return {
    id: "w1",
    type: "pie",
    datasource: {
      key: "cashflow_by_category",
      dimensions: ["category"],
      metrics: ["amount"],
      filters: {},
    },
    style: { title: "Where it went", ...style },
  };
}

const PIE_ANSWER: ReportResolvedWidget = {
  widget_id: "w1",
  widget_type: "pie",
  datasource_key: "cashflow_by_category",
  total_rows: 8,
  question: {
    datasource_key: "cashflow_by_category",
    dimensions: ["category"],
    metrics: ["amount"],
    filters: {},
    from_date: "2026-08-01",
    to_date: "2026-08-31",
    totals: { amount: 2500 },
  },
  dataset: PIE_ROWS,
};

describe("the donut's three fields", () => {
  it("carries the amount in the legend by default", () => {
    /* Her section 25 refuses alternative text on a chart with the reason that "de legenda draagt op
       papier al elke reeks met zijn waarde". A legend of bare names makes that sentence false, so
       the value is the default rather than an option. */
    const { container } = sheet(pieWidget({}), PIE_ANSWER);
    const values = container.querySelectorAll("[data-legend-value]");
    expect(values.length).toBeGreaterThan(0);
    expect(values[0]?.textContent).toContain("1,200");
  });

  it("can carry the share instead, and it is a share of the whole", () => {
    const { container } = sheet(pieWidget({ legendValue: "percent" }), PIE_ANSWER);
    // 1200 of the stamped 2500 — not of the slices that happened to be drawn.
    expect(container.querySelector("[data-legend-value]")?.textContent).toContain("48");
  });

  it("can be taken out, because that is the reader's choice and not the default", () => {
    const { container } = sheet(pieWidget({ legendValue: "none" }), PIE_ANSWER);
    expect(container.querySelector("[data-legend-value]")).toBeNull();
  });

  /* FIVE SEGMENTS, NOT FIVE PLUS ONE. Her ring carries five strokes — `dsl1..dsl5`, 48,6 · 12,4 ·
     9,2 · 9,0 · 20,8 — and the fifth is `Overig`, so "top 5" counts what the ring draws. This
     asserted six, which is what the code did rather than what she drew. */
  it("draws her top five, and the fifth is the rest", () => {
    const { container } = sheet(pieWidget({ segments: 5 }), PIE_ANSWER);
    const labels = [...container.querySelectorAll(".report-chart-legend-label")].map(
      (node) => node.textContent,
    );
    expect(labels).toHaveLength(5);
    expect(labels.at(-1)).toMatch(/Other|Overig/i);
  });

  it("drops the tail rather than collecting it when the bucket is off", () => {
    const { container } = sheet(pieWidget({ segments: 5, otherBucket: false }), PIE_ANSWER);
    const labels = [...container.querySelectorAll(".report-chart-legend-label")].map(
      (node) => node.textContent,
    );
    expect(labels).toHaveLength(5);
    expect(labels.join(" ")).not.toMatch(/Other|Overig/i);
  });

  it("draws every readable segment when the reader asks for all of them, and folds the rest", () => {
    /* Her #190: "Een segment onder 3% is niet meer af te lezen en gaat altijd in Overig — ook bij
       Alles." Three of these eight are under 3% of the ring (50, 40 and 10 of 2.500), so `alles`
       draws the five that can be read and one Overig. This asserted eight, which was the code
       before her floor. */
    const { container } = sheet(pieWidget({ segments: 0 }), PIE_ANSWER);
    const labels = [...container.querySelectorAll(".report-chart-legend-label")].map(
      (node) => node.textContent,
    );
    expect(labels).toHaveLength(6);
    expect(labels.at(-1)).toMatch(/Other|Overig/i);
  });
});

describe("the kerncijfer's caption", () => {
  const widget = (style: Record<string, unknown>): ReportTemplateWidget => ({
    id: "w1",
    type: "kpi",
    datasource: {
      key: "cashflow_by_category",
      dimensions: ["category"],
      metrics: ["amount"],
      filters: {},
    },
    style: { title: "Spent", ...style },
  });
  const answer: ReportResolvedWidget = {
    widget_id: "w1",
    widget_type: "kpi",
    datasource_key: "cashflow_by_category",
    dataset: [{ category: "Housing", amount: 1200 }],
  };

  it("prints what the figure means when the reader writes it", () => {
    const { getByText } = sheet(widget({ subtitle: "Rent and utilities only" }), answer);
    expect(getByText("Rent and utilities only")).toBeTruthy();
  });

  it("says nothing when it is empty", () => {
    const { queryByText } = sheet(widget({}), answer);
    expect(queryByText("Rent and utilities only")).toBeNull();
  });
});

/* ── HER VARIANT 5 · de stroom ─────────────────────────────────────────────────────────────────
 *
 * The paper flow drew a fixed six destinations and a fixed three sources. Those were constants,
 * which is to say the reader could not ask for the other picture — and "Detail: alles" is the
 * picture a household with nine spending categories actually wants.
 */
const FLOW_ROWS = [
  { source: "Salary", target: "Income", amount: 5000 },
  { source: "Income", target: "Housing", amount: 1400 },
  { source: "Income", target: "Groceries", amount: 600 },
  { source: "Income", target: "Energy", amount: 300 },
  { source: "Income", target: "Insurance", amount: 200 },
  { source: "Income", target: "Transport", amount: 180 },
  { source: "Income", target: "Leisure", amount: 120 },
  { source: "Income", target: "Subscriptions", amount: 90 },
  { source: "Income", target: "Charity", amount: 60 },
  { source: "Income", target: "Stamps", amount: 25 },
];

function flowWidget(style: Record<string, unknown>): ReportTemplateWidget {
  return {
    id: "w1",
    type: "sankey",
    datasource: {
      key: "money_flow",
      dimensions: ["source", "target"],
      metrics: ["amount"],
      filters: {},
    },
    style: { title: "Money flow", ...style },
  };
}

const FLOW_ANSWER: ReportResolvedWidget = {
  widget_id: "w1",
  widget_type: "sankey",
  datasource_key: "money_flow",
  dataset: FLOW_ROWS,
};

function flowColumns(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll("[data-flow-label]")).map(
    (node) => node.getAttribute("data-flow-label") ?? "",
  );
}

describe("the flow's Detail", () => {
  it("keeps the drawn cap on Hoofdcategorieën", () => {
    const { container } = sheet(flowWidget({ flowMerge: 0 }), FLOW_ANSWER);
    /* Six destinations plus one rest column — the shape her sheet draws. The rest column is a
       column too, so the count is seven and the ninth category is not among the labels. */
    expect(flowColumns(container)).toHaveLength(7);
    expect(flowColumns(container)).not.toContain("Stamps");
  });

  it("lifts the cap on Alles", () => {
    const { container } = sheet(flowWidget({ flowDetail: "all", flowMerge: 0 }), FLOW_ANSWER);
    const labels = flowColumns(container);
    expect(labels).toContain("Stamps");
    expect(labels.length).toBeGreaterThan(7);
  });
});

describe("the flow's Kleinste takken", () => {
  it("folds a branch below the share into the rest, and says how many", () => {
    const { container } = sheet(flowWidget({ flowDetail: "all", flowMerge: 5 }), FLOW_ANSWER);
    const labels = flowColumns(container);
    /* Charity is 60 of 2975 — two per cent — so at a five per cent floor it is not its own
       branch. The rest column that swallowed it is still drawn, because a branch that is not
       shown is not a branch that did not happen. */
    expect(labels).not.toContain("Charity");
    expect(container.querySelector('[data-flow-column="rest"]')).toBeTruthy();
  });

  it("shows every branch when the reader turns the fold off", () => {
    const { container } = sheet(flowWidget({ flowDetail: "all", flowMerge: 0 }), FLOW_ANSWER);
    expect(flowColumns(container)).toContain("Charity");
  });
});

describe("the flow's Bedragen bij de takken", () => {
  it("hides the amounts without hiding the names", () => {
    const on = sheet(flowWidget({ flowValues: true }), FLOW_ANSWER);
    const off = sheet(flowWidget({ flowValues: false }), FLOW_ANSWER);
    /* POINTING AT THE AMOUNT, not at "a span inside a column". The first version of this
       assertion counted every direct child span and found seven where it expected none — the
       label under the bar is a span too. It would have passed for the wrong reason if the default
       had been the other way round, which is the shape of a test that measures nothing. */
    const visibleAmounts = (root: HTMLElement) =>
      Array.from(root.querySelectorAll("[data-flow-amount]")).filter(
        (node) => !node.className.includes("invisible"),
      ).length;
    expect(visibleAmounts(on.container)).toBeGreaterThan(0);
    expect(visibleAmounts(off.container)).toBe(0);
    // The names survive: a picture of unlabelled bars is not the quieter version of this block.
    expect(flowColumns(off.container)).toContain("Housing");
  });
});

/* ── HER VARIANT 6 · "het overzicht" ────────────────────────────────────────────────────────
 *
 * "Regels" is not a row count. A statement carries section totals and the detail lines under them,
 * and asking a reader for a number would be asking about the wrong thing.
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
  { group: "expense", kind: "line", label: "Housing", amount: 1400, previous: 1400, delta_pct: 0 },
  {
    group: "expense",
    kind: "line",
    label: "Groceries",
    amount: 600,
    previous: 550,
    delta_pct: 9.1,
  },
  {
    group: "expense",
    kind: "total",
    label: "Total expenses",
    amount: 2000,
    previous: 1950,
    delta_pct: 2.6,
  },
  {
    group: "result",
    kind: "total",
    label: "Net result",
    amount: 2000,
    previous: 1850,
    delta_pct: 8.1,
  },
];

function statementWidget(style: Record<string, unknown>): ReportTemplateWidget {
  return {
    id: "w1",
    type: "statement",
    datasource: {
      key: "profit_loss",
      dimensions: ["line"],
      metrics: ["amount", "previous", "delta_pct"],
      filters: {},
    },
    style: { title: "Result", ...style },
  };
}

const STATEMENT_ANSWER: ReportResolvedWidget = {
  widget_id: "w1",
  widget_type: "statement",
  datasource_key: "profit_loss",
  dataset: STATEMENT_ROWS,
};

function statementLabels(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll("[data-statement-label]")).map(
    (node) => node.getAttribute("data-statement-label") ?? "",
  );
}

describe("the statement's Regels", () => {
  it("draws the section totals on Hoofdregels", () => {
    const { container } = sheet(statementWidget({ statementRows: "main" }), STATEMENT_ANSWER);
    expect(statementLabels(container)).toEqual(["Total income", "Total expenses", "Net result"]);
  });

  it("draws every line on Alle regels", () => {
    const { container } = sheet(statementWidget({ statementRows: "all" }), STATEMENT_ANSWER);
    expect(statementLabels(container)).toContain("Groceries");
    expect(statementLabels(container)).toHaveLength(6);
  });

  it("leaves a report saved before the chip existed exactly as it was", () => {
    /* THE ONE THAT PROTECTS SOMEBODY ELSE'S REPORT. Her inspector draws Hoofdregels selected, and
       that is what a NEW block gets; a saved block carries no opinion, and reading "no opinion" as
       her default would have deleted the detail lines out of every existing statement on the day
       this control shipped. */
    const { container } = sheet(statementWidget({}), STATEMENT_ANSWER);
    expect(statementLabels(container)).toHaveLength(6);
  });
});

describe("the statement's Vergelijkkolom", () => {
  it("prints the comparison by default", () => {
    const { container } = sheet(statementWidget({}), STATEMENT_ANSWER);
    expect(container.querySelectorAll("[data-statement-compare]").length).toBeGreaterThan(0);
  });

  it("drops it for this one block when the reader turns it off", () => {
    const { container } = sheet(statementWidget({ compareColumn: false }), STATEMENT_ANSWER);
    expect(container.querySelectorAll("[data-statement-compare]")).toHaveLength(0);
  });

  it("stands, and says so in every cell, when the previous window lies before the data", () => {
    /* THREE STATES ON THE WIRE (planner `_shape_comparison`, 13 September): asked-and-absent is
       `previous: null`, never a zero. Testing the value for zero hid the whole column, so the
       sentence her §26.4 owes the reader — "no comparison" — was never printed. */
    const rows = STATEMENT_ROWS.map((r) => ({ ...r, previous: null, delta_pct: null }));
    const { container } = sheet(statementWidget({}), { ...STATEMENT_ANSWER, dataset: rows });
    const cells = Array.from(container.querySelectorAll("[data-statement-compare]"));
    expect(cells).toHaveLength(STATEMENT_ROWS.length);
    for (const cell of cells) expect(cell.textContent).toBe("no comparison");
  });

  it("is not drawn when nobody asked, which is a row with no previous at all", () => {
    const rows = STATEMENT_ROWS.map(({ group, kind, label, amount }) => ({
      group,
      kind,
      label,
      amount,
    }));
    const { container } = sheet(statementWidget({}), { ...STATEMENT_ANSWER, dataset: rows });
    expect(container.querySelectorAll("[data-statement-compare]")).toHaveLength(0);
  });
});

describe("the statement's % van inkomsten", () => {
  it("is off until it is asked for", () => {
    const { container } = sheet(statementWidget({}), STATEMENT_ANSWER);
    expect(container.querySelectorAll("[data-statement-share]")).toHaveLength(0);
  });

  it("divides by the income total the statement carries, not by the rows on show", () => {
    /* Housing is 1400 of the 4000 income total = 35%. Had the denominator been the sum of the
       drawn lines it would have been 1400/6000, and the column would have read 23% — a number
       that is wrong in a way no reader could see. */
    const { container } = sheet(
      statementWidget({ statementRows: "all", percentOfIncome: true }),
      STATEMENT_ANSWER,
    );
    const row = container.querySelector('[data-statement-label="Housing"]');
    expect(row?.querySelector("[data-statement-share]")?.textContent).toContain("35");
  });
});
