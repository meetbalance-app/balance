/**
 * THE PRINTED MONEY FLOW, RENDERED — every figure on it, against the data it claims to describe.
 *
 * WHY THIS FILE EXISTS AT ALL, and it is not a happy reason. When the paper surface was built, the
 * one test that reached the flow went red, because the surface it was written for had stopped
 * drawing a sankey. It was moved to the canvas, where it still passed — and the shape that had
 * just been built was left with no test on it. The gate was green on 76 of 76 stages while the
 * printed page carried four separate wrong numbers, because the only thing measuring that page was
 * a test that had been quietly pointed somewhere else.
 *
 * A test that goes red because the surface changed is a test about the surface that changed.
 * Moving it to a surface where it still passes leaves it guarding the thing that did not move.
 * That rule is now written down in `docs/rules/working-practice.md`; this file is the other half.
 *
 * EVERY ASSERTION HERE FAILS ON THE CODE AS SHIPPED IN #726 — each was run against it first. The
 * numbers are exact for that reason: a bound like "more than zero" passed on all four defects.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";
import { GeneratedWidgetVisualization } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

function widget(
  key: string,
  dimensions: string[],
  metrics: string[] = ["amount"],
): ReportTemplateWidget {
  return {
    id: "flow",
    type: "sankey",
    datasource: { key, dimensions, metrics, filters: {} },
    style: { title: "Where the money went" },
  };
}

function renderPaper(w: ReportTemplateWidget, dataset: Array<Record<string, unknown>>) {
  const resolved: ReportResolvedWidget = {
    widget_id: "flow",
    widget_type: "sankey",
    datasource_key: w.datasource!.key,
    dataset,
  };
  return renderWithI18n(
    <GeneratedWidgetVisualization
      widget={w}
      resolved={resolved}
      period={{ fromDate: "2026-01-01", toDate: "2026-12-31" }}
      surface="paper"
    />,
  );
}

const columns = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>("[data-flow-column]")).map((el) => ({
    kind: el.getAttribute("data-flow-column"),
    label: el.getAttribute("data-flow-label") ?? "",
    value: Number(el.getAttribute("data-flow-value")),
    ink: el.getAttribute("data-flow-ink") ?? "",
  }));

const segments = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>("[data-flow-source]")).map((el) => ({
    label: el.getAttribute("data-flow-source") ?? "",
    value: Number(el.getAttribute("data-flow-value")),
    fill: el.getAttribute("data-flow-fill") ?? "",
  }));

/**
 * `money_flow` as the planner emits it: every income category into a hub, the hub out to spending,
 * and the surplus on to a synthetic "Savings" node. Twelve destinations, so paper draws six and
 * folds six — the case where the shipped code's count and its amount came from different lists.
 */
const SPEND = [1200, 900, 800, 700, 600, 500, 400, 300, 250, 200, 150, 100];
const MONEY_FLOW = [
  { source: "Salary", target: "Income", amount: 5000 },
  { source: "Freelance", target: "Income", amount: 1500 },
  { source: "Rent received", target: "Income", amount: 900 },
  { source: "Interest", target: "Income", amount: 400 },
  ...SPEND.map((amount, i) => ({
    source: "Income",
    target: `Category ${String(i + 1).padStart(2, "0")}`,
    amount,
  })),
  { source: "Income", target: "Savings", amount: 1700 },
];

describe("the printed money flow closes on its own totals", () => {
  it("adds the folded destinations in whole cents (#1850)", () => {
    // In floats 0.57 + 0.5 + 0.43 is 1.4999999999999998; the rest column is 1.50 exactly.
    const small = [1200, 900, 800, 700, 600, 500, 0.57, 0.5, 0.43];
    const { container } = renderPaper(widget("money_flow", ["source", "target"]), [
      { source: "Salary", target: "Income", amount: 4701.5 },
      ...small.map((amount, i) => ({ source: "Income", target: `Category ${i + 1}`, amount })),
    ]);
    const rest = columns(container).filter((c) => c.kind === "rest");
    expect(rest).toHaveLength(1);
    expect(rest[0]!.value).toBe(1.5);
  });

  it("names the remainder with the money of every destination it folded", () => {
    const { container } = renderPaper(widget("money_flow", ["source", "target"]), MONEY_FLOW);
    const drawn = columns(container);
    const rest = drawn.filter((c) => c.kind === "rest");
    expect(rest).toHaveLength(1);

    // The six paper folded are 400+300+250+200+150+100. The shipped code summed the tail of an
    // eight-entry legend instead — 400+300 — and printed € 700 above a column labelled "6 others".
    expect(rest[0]!.value).toBe(1400);
    // HER §2 (ANTWOORD-geldstroomtekening): one rest column, "Overige uitgaven", the amount and
    // no count — a count of what was folded is not what the reader asked. This read "6 other
    // categories" until the count went.
    expect(rest[0]!.label).toBe("Other spending");
    expect(rest[0]!.label).not.toMatch(/[0-9]/);

    // And the picture closes: every euro that left the hub is on exactly one column.
    const spend = drawn.filter((c) => c.kind !== "savings");
    expect(spend.reduce((sum, c) => sum + c.value, 0)).toBe(SPEND.reduce((a, b) => a + b, 0));
  });

  it("draws savings as what was kept, not as a seventh way of spending", () => {
    const { container } = renderPaper(widget("money_flow", ["source", "target"]), MONEY_FLOW);
    const drawn = columns(container);

    const savings = drawn.filter((c) => c.kind === "savings");
    expect(savings, "the surplus is drawn as its own kind of column").toHaveLength(1);
    expect(savings[0]!.value).toBe(1700);
    // Last, as in her drawing — after the remainder, not ranked among the spending.
    expect(drawn[drawn.length - 1]!.kind).toBe("savings");
    expect(drawn.filter((c) => c.kind === "destination").map((c) => c.label)).not.toContain(
      "Savings",
    );

    /* HER TRANSFER TONE, and it used to be her green — which was our reading, not hers.
       §26.1 and TOETS A7 both say the branch carries the OVERBOEKINGSTOON with a vertical stripe:
       money moved between two of the household's own accounts was earned once, and the income ink
       makes the claim a second time. */
    expect(savings[0]!.ink.startsWith("rgb(var(--c-transfer))")).toBe(true);
    expect(savings[0]!.ink).toContain("vertical");

    /* AND NO AMOUNT IN THE COLUMN CARRIES A SIGN GLYPH. This asserted the opposite — one figure
       prefixed `+` — on the strength of a comment claiming her drawing writes one. Her markup
       writes `€ 1.610,00` beside `Gespaard` and nothing else, and seen as an image the reason is
       plain: the glyph sits inside the right-aligned value cell, so the one row it decorated was
       the one row whose amount did not land on the column's rail. What sets the row apart is the
       rule above it, its ink and its swatch — all three asserted above. */
    const amounts = Array.from(container.querySelectorAll(".num")).map(
      (el) => el.textContent ?? "",
    );
    expect(amounts.length, "the column prints its figures").toBeGreaterThan(0);
    expect(amounts.filter((text) => /^[+\u2212-]/.test(text.trim()))).toHaveLength(0);
  });

  it("draws what stayed on the account as kept too, and keeps the transfer footnote off it", () => {
    /* `Retained` is the node added on 2 September, when `Savings` stopped being the leftover and
       became the MEASURED transfer to your own savings accounts. What is left after spending and
       transferring is a different fact and needs a different name — and it must not walk into the
       expense inks, which is exactly the defect #726 finding G fixed for the node before it.

       AND THE FOOTNOTE STAYS ON THE TRANSFER. "Overboekingen tussen eigen rekeningen tellen niet
       mee als uitgave" describes a move. A sheet whose only kept column is `Retained` moved
       nothing, so that sentence there would be a caption for something that did not happen. */
    const withRetained = [
      ...MONEY_FLOW.filter((row) => row.target !== "Savings"),
      { source: "Income", target: "Savings", amount: 400 },
      { source: "Income", target: "Retained", amount: 1300 },
    ];
    const { container } = renderPaper(widget("money_flow", ["source", "target"]), withRetained);
    const drawn = columns(container);

    const retained = drawn.filter((c) => c.kind === "retained");
    expect(retained, "what stayed is drawn as its own kind").toHaveLength(1);
    expect(retained[0]!.value).toBe(1300);
    expect(drawn.filter((c) => c.kind === "destination").map((c) => c.label)).not.toContain(
      "Retained",
    );
    // Both kept columns last, the transfer before what simply stayed.
    expect(drawn.slice(-2).map((c) => c.kind)).toEqual(["savings", "retained"]);
    expect(retained[0]!.ink.startsWith("rgb(var(--c-transfer))")).toBe(true);

    expect(
      container.querySelector("[data-flow-transfer-note]"),
      "a transfer was made",
    ).not.toBeNull();

    /* THE INVERSION. With no transfer at all the sentence must go — otherwise the assertion above
       passes on a component that prints it unconditionally, which is the state this replaced. */
    const noTransfer = [
      ...MONEY_FLOW.filter((row) => row.target !== "Savings"),
      { source: "Income", target: "Retained", amount: 1700 },
    ];
    const second = renderPaper(widget("money_flow", ["source", "target"]), noTransfer);
    const keptOnly = columns(second.container).filter((c) => c.kind === "retained");
    expect(keptOnly, "still drawn as kept").toHaveLength(1);
    expect(
      second.container.querySelector("[data-flow-transfer-note]"),
      "nothing was transferred, so nothing says it was",
    ).toBeNull();
  });

  it("gives the income bar the whole income to divide, and a segment for what it does not name", () => {
    const { container } = renderPaper(widget("money_flow", ["source", "target"]), MONEY_FLOW);
    const bar = segments(container);

    // Four income sources, three drawn. The fourth is not dropped: it becomes the remainder
    // segment, so the bar is the income and not the top three rescaled to look like it.
    expect(bar.map((s) => s.value)).toEqual([5000, 1500, 900, 400]);
    expect(bar.reduce((sum, s) => sum + s.value, 0)).toBe(7800);

    /* AND THE COLUMN CLOSES ON THAT TOTAL, which is a stronger check than the one it replaces.
       The old assertion measured the widths of a bar's segments and asked them to sum to 100% —
       true of any set of shares, including shares of the wrong whole. Her ledger prints the total
       as text, so the reader and the test can both add the rows up and compare it. */
    const total = container.querySelector("[data-ledger-total] [data-ledger-value]");
    expect(total?.textContent, "the source column closes on a printed total").toBeTruthy();
    /* DIGITS ONLY, IN CENTS. Guessing which of `.` and `,` is the decimal mark is how a test comes
       to read 7,8 out of 7.800,00 and call a correct total a failure. Every printed amount on this
       sheet carries both decimals, so stripping to digits is exact and locale-proof. */
    const cents = Number((total!.textContent ?? "").replace(/\D/g, ""));
    expect(cents).toBe(Math.round(bar.reduce((sum, s) => sum + s.value, 0) * 100));
  });

  it("says its total is over a slice when the rows were cut, and never prints the stamp", () => {
    /* #737, TABLE 1. `_apply_row_limit` cuts the dataset upstream and stamps `total_rows`, so
       the page can only add up what it was given — and the ledger added it up and called it the
       whole. The stamp is NOT the answer on a flow: every `money_flow` row is one leg through the
       hub, so the whole dataset's `amount` sums income AND spending — 15.600 for a household that
       earned 7.800. The total stays the drawn one; the sentence under it is what is new. */
    const resolved: ReportResolvedWidget = {
      widget_id: "flow",
      widget_type: "sankey",
      datasource_key: "money_flow",
      dataset: MONEY_FLOW,
      total_rows: MONEY_FLOW.length + 5,
      question: {
        datasource_key: "money_flow",
        dimensions: ["source", "target"],
        metrics: ["amount"],
        filters: {},
        from_date: "2026-01-01",
        to_date: "2026-12-31",
        totals: { amount: 15600 },
      },
    };
    const paper = (answer: ReportResolvedWidget) =>
      renderWithI18n(
        <GeneratedWidgetVisualization
          widget={widget("money_flow", ["source", "target"])}
          resolved={answer}
          period={{ fromDate: "2026-01-01", toDate: "2026-12-31" }}
          surface="paper"
        />,
      ).container;

    const cut = paper(resolved);
    const total = cut.querySelector("[data-ledger-total] [data-ledger-value]");
    const cents = Number((total?.textContent ?? "").replace(/\D/g, ""));
    expect(cents, "the drawn income, never the stamp").toBe(780000);
    const note = cut.querySelector("[data-flow-cut-note]");
    expect(note, "the column says its total is over a slice").not.toBeNull();
    expect(note?.getAttribute("data-flow-cut-note")).toBe("5");
    expect(note?.textContent).toContain(String(MONEY_FLOW.length));
    expect(note?.textContent).toContain(String(MONEY_FLOW.length + 5));

    /* THE INVERSION: every row delivered, no sentence — it appears only when it is true. */
    const whole = paper({ ...resolved, total_rows: MONEY_FLOW.length });
    expect(whole.querySelector("[data-flow-cut-note]")).toBeNull();
  });

  it("draws the income greens from tokens, not from literals beside the shape", () => {
    /* Her ruling on the two-greens question (§3, asked 12 September): keep #3D6B54 / #6B8F76 and
       name them. Until then the second and third income segment carried the hex itself, which is
       the one form `check-token-literals.mjs` cannot see — a literal that matches NO token is a
       colour outside the palette, not a duplicate. So the assertion is on the rendered fill. */
    const { container } = renderPaper(widget("money_flow", ["source", "target"]), MONEY_FLOW);
    const fills = segments(container).map((s) => s.fill);
    expect(fills.slice(0, 3)).toEqual([
      "rgb(var(--c-income))",
      "rgb(var(--c-income-2))",
      "rgb(var(--c-income-3))",
    ]);
    expect(fills.some((fill) => /^#[0-9a-f]{6}$/i.test(fill))).toBe(false);
  });

  it("does not paint months in the income greens, and says what the bar is", () => {
    // Four of the five shipped sankey presets are cashflow_by_category over month x category, so
    // the bar's "sources" are MONTHS. It was drawn in --c-income with no heading at all.
    const monthly = [
      { month: "2026-03", category: "Rent", amount: 1500 },
      { month: "2026-03", category: "Groceries", amount: 600 },
      { month: "2026-11", category: "Rent", amount: 1500 },
      { month: "2026-07", category: "Groceries", amount: 700 },
    ];
    const { container } = renderPaper(
      widget("cashflow_by_category", ["month", "category"]),
      monthly,
    );

    const fills = segments(container).map((s) => s.fill);
    expect(fills.length).toBeGreaterThan(0);
    expect(fills.some((fill) => fill.includes("--c-income"))).toBe(false);

    const heading = container.querySelector(".label-micro");
    expect(heading?.textContent, "the bar names its own axis").toBeTruthy();
    expect(heading?.textContent?.toLowerCase()).toContain("month");
  });

  it("prints both decimals on a stele, like every other amount on the page", () => {
    /* Point 4 of her paper answer is "altijd EUR, altijd twee decimalen", and these were the one
       set of printed amounts still in whole euros — beside an income bar whose own labels carried
       cents. Her drawing writes them whole; the owner ruled for the rule over the drawing, and
       that difference is in the letter to her rather than silently decided here. */
    const { container } = renderPaper(widget("money_flow", ["source", "target"]), [
      ...MONEY_FLOW.filter((f) => f.target !== "Category 01"),
      { source: "Income", target: "Category 01", amount: 1234.56 },
    ]);
    const amounts = Array.from(
      container.querySelectorAll<HTMLElement>("[data-flow-column] .num"),
    ).map((el) => (el.textContent ?? "").trim());
    expect(amounts.length).toBeGreaterThan(0);
    expect(
      amounts.some((text) => /1[.,]234[.,]56/.test(text)),
      amounts.join(" | "),
    ).toBe(true);
    // And not one of them rounds: every drawn amount carries a decimal separator with two digits.
    expect(amounts.filter((text) => !/\d[.,]\d\d(\s|$)/.test(text))).toEqual([]);
  });

  it("gives no two columns the same step and texture", () => {
    // Her ladder has four steps and paper draws up to eight columns, so a repeated STEP is
    // certain. What may not repeat is the pair: that is the second channel, and it is the whole
    // reason ADR-0017's texture survives a lightness ramp.
    const { container } = renderPaper(widget("money_flow", ["source", "target"]), MONEY_FLOW);
    const inks = columns(container).map((c) => c.ink);
    expect(inks.length).toBeGreaterThanOrEqual(7);
    expect(new Set(inks).size).toBe(inks.length);
  });

  it("keeps a destination's step when the period changes its rank", () => {
    // ADR-0017's whole point, asserted on the surface that was about to lose it: colour follows
    // the entity, so two reports of the same household are comparable side by side.
    const swapped: Record<string, number> = { "Category 01": 500, "Category 06": 1200 };
    const reversed = MONEY_FLOW.map((flow) =>
      swapped[flow.target] === undefined ? flow : { ...flow, amount: swapped[flow.target]! },
    );
    const first = columns(
      renderPaper(widget("money_flow", ["source", "target"]), MONEY_FLOW).container,
    );
    const second = columns(
      renderPaper(widget("money_flow", ["source", "target"]), reversed).container,
    );

    const inkOf = (rows: ReturnType<typeof columns>, label: string) =>
      rows.find((c) => c.label === label)?.ink;
    // Category 01 and Category 06 trade places — first becomes sixth and sixth becomes first —
    // and both are drawn exactly as they were. Rank-keyed inks would have swapped them.
    expect(inkOf(first, "Category 01")).toBeTruthy();
    expect(inkOf(first, "Category 06")).toBeTruthy();
    expect(inkOf(second, "Category 01")).toBe(inkOf(first, "Category 01"));
    expect(inkOf(second, "Category 06")).toBe(inkOf(first, "Category 06"));
    // The instrument: the ranks really did move.
    expect(first[0]!.label).toBe("Category 01");
    expect(second[0]!.label).toBe("Category 06");
  });
});
