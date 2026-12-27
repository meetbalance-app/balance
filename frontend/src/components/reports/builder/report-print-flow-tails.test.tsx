/**
 * Rule 43 — savings is money kept, not a seventh way of spending. The planner balances
 * `money_flow` with the English tails `Savings`, `Retained`, `Drawdown`; the sheet keeps two out of
 * the spending columns by a lowercased match on its own constants, and nothing joined the two
 * literals: each suite fed its own copy, so a rename on either side stayed green while kept money
 * ranked first among the spending, pushed a category into the fold and wore a spending ink
 * (#726, finding G). So the labels here are READ from the planner and fed to the sheet as sent.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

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

/**
 * The planner's synthetic nodes by the name the planner gives each: every `name = _unique("…")`
 * inside `_dataset_money_flow`. An extractor that finds nothing FAILS — a renamed function or a
 * reshaped call must never read as agreement.
 */
function plannerTails(): Map<string, string> {
  const planner = readFileSync(
    resolve(__dirname, "../../../../../backend/app/services/report_planner.py"),
    "utf8",
  );
  const start = planner.indexOf("async def _dataset_money_flow(");
  expect(start, "report_planner.py no longer defines `_dataset_money_flow`").toBeGreaterThan(-1);
  const from = planner.slice(start);
  const next = from.slice(1).search(/^(?:async )?def /m);
  const body = next === -1 ? from : from.slice(0, next + 1);

  const tails = new Map<string, string>();
  for (const match of body.matchAll(/^\s+(\w+) = _unique\("([^"\n]+)"\)/gm)) {
    const [, name, label] = match;
    if (name && label) tails.set(name, label);
  }
  expect(
    [...tails.keys()],
    'no `name = _unique("…")` inside `_dataset_money_flow` — the extractor found nothing',
  ).not.toHaveLength(0);
  return tails;
}

function tail(tails: Map<string, string>, name: string): string {
  const label = tails.get(name);
  if (label === undefined) {
    throw new Error(`the planner no longer writes \`${name} = _unique("…")\``);
  }
  return label;
}

const WIDGET: ReportTemplateWidget = {
  id: "flow",
  type: "sankey",
  datasource: {
    key: "money_flow",
    dimensions: ["source", "target"],
    metrics: ["amount"],
    filters: {},
  },
  style: { title: "Where the money went" },
};

function renderPaper(dataset: Array<Record<string, unknown>>) {
  const resolved: ReportResolvedWidget = {
    widget_id: "flow",
    widget_type: "sankey",
    datasource_key: "money_flow",
    dataset,
  };
  return renderWithI18n(
    <GeneratedWidgetVisualization
      widget={WIDGET}
      resolved={resolved}
      period={{ fromDate: "2026-01-01", toDate: "2026-12-31" }}
      surface="paper"
    />,
  );
}

const columns = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>("[data-flow-column]")).map((el) => ({
    kind: el.getAttribute("data-flow-column"),
    value: Number(el.getAttribute("data-flow-value")),
    ink: el.getAttribute("data-flow-ink") ?? "",
  }));

function segmentFill(container: HTMLElement, value: number): string | null | undefined {
  const segments = Array.from(container.querySelectorAll<HTMLElement>("[data-flow-source]"));
  const segment = segments.find((el) => Number(el.getAttribute("data-flow-value")) === value);
  return segment?.getAttribute("data-flow-fill");
}

describe("the printed money flow knows the planner's tail nodes by the planner's spelling", () => {
  it("draws the planner's Savings and Retained as money kept, after the spending columns", () => {
    const tails = plannerTails();
    const { container } = renderPaper([
      { source: "Salary", target: "Income", amount: 5000 },
      { source: "Income", target: "Rent", amount: 1200 },
      { source: "Income", target: "Groceries", amount: 800 },
      { source: "Income", target: tail(tails, "savings"), amount: 1700 },
      { source: "Income", target: tail(tails, "retained"), amount: 1300 },
    ]);
    const drawn = columns(container);
    expect(drawn, "the sheet drew no flow columns at all").not.toHaveLength(0);

    // Each tail is its own kind of column, carrying the money the planner gave it.
    expect(drawn.filter((c) => c.kind === "savings").map((c) => c.value)).toEqual([1700]);
    expect(drawn.filter((c) => c.kind === "retained").map((c) => c.value)).toEqual([1300]);

    // Never summed into spending: the spending columns close on the two categories alone. With
    // an unrecognised label the 1700 ranks FIRST among them and this reads 3700.
    const spending = drawn.filter((c) => c.kind === "destination" || c.kind === "rest");
    expect(spending.reduce((sum, c) => sum + c.value, 0)).toBe(2000);

    // Last, after the spending, and in the transfer tone rather than a spending ink.
    expect(drawn.slice(-2).map((c) => c.kind)).toEqual(["savings", "retained"]);
    for (const kept of drawn.slice(-2)) {
      expect(kept.ink.startsWith("rgb(var(--c-transfer))")).toBe(true);
    }
  });

  it("does not paint the planner's Drawdown in the ink an income of the same rank wears", () => {
    const tails = plannerTails();
    const deficit = (second: string) => [
      { source: "Salary", target: "Income", amount: 3000 },
      { source: second, target: "Income", amount: 500 },
      { source: "Income", target: "Rent", amount: 2000 },
      { source: "Income", target: "Groceries", amount: 1500 },
    ];
    const drawdown = segmentFill(renderPaper(deficit(tail(tails, "drawdown"))).container, 500);
    const earned = segmentFill(renderPaper(deficit("Freelance")).container, 500);
    expect(drawdown, "the drawdown segment was not drawn").toBeTruthy();
    expect(earned, "the income segment was not drawn").toBeTruthy();
    // Money taken out of savings to cover a deficit is not earnings. With an unrecognised label
    // the segment wears the second income green and the two fills come out equal.
    expect(drawdown).not.toBe(earned);
  });
});
