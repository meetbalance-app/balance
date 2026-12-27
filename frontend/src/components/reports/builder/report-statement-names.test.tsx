/**
 * A STATEMENT'S LINES, READ AS LINES AND NAMED IN THE READER'S LANGUAGE (#1782).
 *
 * The balance preset's donut "What it is made of" reads `balance_statement` over `line`, and a
 * statement's rows carry that line's name as `label` — so the asked dimension was found on no row
 * and the chart fell back to row zero's first key, `group`: slices called `asset` and `result`,
 * with the statement's own totals (`Total assets`, `Net worth`) drawn as shares of themselves.
 *
 * A profit and loss or cash flow statement lists categories as lines, and printed the stored name —
 * English on every install — on the sheet and in the appendix, because the rows carried no id. A
 * line that is a category now carries it beside its name (`label_category_id`, the planner), and
 * the one lookup names it (`categoryNames.<id>`).
 */
import { waitFor } from "@testing-library/react";
import { beforeAll, describe, expect, it } from "vitest";

import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";
import nl from "@/lib/i18n/messages/nl.json";
import { renderWithI18n } from "@/test/render";

import { GeneratedWidgetVisualization, ReportPrintDocument } from "./report-print-document";

const B = nl.reports.builderUi;
const PERIOD = { from_date: "2026-08-01", to_date: "2026-08-31" };

function widgetOf(
  id: string,
  type: string,
  key: string,
  metrics: string[] = ["amount"],
): ReportTemplateWidget {
  return {
    id,
    type,
    datasource: { key, dimensions: ["line"], metrics, filters: {} },
    style: { title: "" },
  } as unknown as ReportTemplateWidget;
}

function answerOf(
  widget: ReportTemplateWidget,
  dataset: Array<Record<string, unknown>>,
): ReportResolvedWidget {
  const source = widget.datasource!;
  return {
    widget_id: widget.id,
    widget_type: widget.type,
    datasource_key: source.key,
    total_rows: dataset.length,
    question: {
      ...PERIOD,
      datasource_key: source.key,
      dimensions: source.dimensions,
      metrics: source.metrics,
      filters: {},
    },
    dataset,
  } as unknown as ReportResolvedWidget;
}

function line(group: string, kind: string, label: string, amount: number, extra = {}) {
  return { group, kind, label, amount, previous: 0, delta: amount, delta_pct: null, ...extra };
}

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

describe("the balance statement's donut", () => {
  it("draws one slice per line, named as the statement names it, and no total", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    const pie = widgetOf("p1", "pie", "balance_statement");
    const { container } = renderWithI18n(
      <GeneratedWidgetVisualization
        widget={pie}
        resolved={answerOf(pie, [
          line("asset", "line", "Cash & bank", 5000),
          line("asset", "line", "Investments", 3000),
          line("asset", "total", "Total assets", 8000),
          line("liability", "line", "Loan accounts", 1000),
          line("liability", "total", "Total liabilities", 1000),
          line("result", "total", "Net worth", 7000),
        ])}
        period={{ fromDate: PERIOD.from_date, toDate: PERIOD.to_date }}
        surface="paper"
      />,
    );
    const names = () =>
      Array.from(
        container.querySelectorAll(".report-chart-legend-label"),
        (el) => el.textContent ?? "",
      );
    await waitFor(() => expect(names()).toContain(B.serverLabel.cash_bank));
    expect(names()).toEqual([
      B.serverLabel.cash_bank,
      B.serverLabel.investments,
      B.serverLabel.loan_accounts,
    ]);
  });
});

const PNL_ROWS = [
  line("income", "line", "Salary", 3200, { label_category_id: "cat_salary" }),
  line("income", "total", "Total income", 3200),
  line("expense", "line", "Groceries", 420, { label_category_id: "cat_groceries" }),
  line("expense", "line", "Vioolles", 60, { label_category_id: "c_9f2a" }),
  line("expense", "total", "Total expenses", 480),
  line("result", "total", "Net result", 2720),
];
const ENGLISH = /\b(Groceries|Salary)\b/;

describe("a statement's category lines", () => {
  it("are named in Dutch on the sheet", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    const statement = widgetOf("s1", "statement", "profit_loss");
    const { container } = renderWithI18n(
      <GeneratedWidgetVisualization
        widget={statement}
        resolved={answerOf(statement, PNL_ROWS)}
        period={{ fromDate: PERIOD.from_date, toDate: PERIOD.to_date }}
        surface="paper"
      />,
    );
    const lines = () =>
      Array.from(
        container.querySelectorAll("[data-statement-label] td:first-child"),
        (td) => td.textContent ?? "",
      );
    await waitFor(() => expect(lines()).toContain(nl.categoryNames.cat_groceries));
    expect(lines()).toEqual([
      nl.categoryNames.cat_salary,
      B.serverLabel.total_income,
      nl.categoryNames.cat_groceries,
      "Vioolles",
      B.serverLabel.total_expenses,
      B.serverLabel.net_result,
    ]);
  });

  it("are named in Dutch in the data appendix, and their ids are no column of it", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    const statement = widgetOf("s1", "statement", "cashflow_statement");
    const { container } = renderWithI18n(
      <ReportPrintDocument
        config={
          {
            layout: [{ widgetId: "s1", x: 0, y: 0, w: 12, h: 5 }],
            widgets: [statement],
          } as unknown as ReportTemplateConfig
        }
        resolvedWidgets={[answerOf(statement, PNL_ROWS)]}
        templateName="Kasstroom"
        templateDescription=""
        fromDate={PERIOD.from_date}
        toDate={PERIOD.to_date}
        generatedAt="2026-09-01T06:12:00"
      />,
    );
    const appendix = () =>
      container.querySelector(".report-print-appendix-table")?.textContent?.trim() ?? "";
    await waitFor(() => expect(appendix()).toContain(nl.categoryNames.cat_groceries));
    expect(appendix()).not.toMatch(ENGLISH);
    expect(appendix()).not.toContain("cat_");
  });
});
