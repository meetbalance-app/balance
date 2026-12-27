/**
 * A FLOW NAMES A CURATED CATEGORY IN THE READER'S LANGUAGE (#1782).
 *
 * The sheet names a curated category by `categoryNames.<id>` (#912), and a flow row carried only
 * the stored name — English on every install — so a Dutch flow printed `Groceries` and `Salary`
 * beside a donut that read `Boodschappen`, on the sheet and in its appendix. The planner now writes
 * the id of each end that is a category beside it (`source_category_id` / `target_category_id`);
 * the planner's own nodes carry none and keep the name they are translated by (#1683). A flow over
 * `cashflow_by_category` (month → category) always carried `category_id`; the sheet read its nodes
 * by name and printed them in English too.
 */
import { waitFor } from "@testing-library/react";
import { beforeAll, describe, expect, it } from "vitest";

import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";
import nl from "@/lib/i18n/messages/nl.json";
import { renderWithI18n } from "@/test/render";

import { GeneratedWidgetVisualization, ReportPrintDocument } from "./report-print-document";

const NAMES = nl.categoryNames;
const SERVER = nl.reports.builderUi.serverLabel;
const ENGLISH = /\b(Groceries|Salary|Uncategori[sz]ed)\b/;
const PERIOD = { from_date: "2026-08-01", to_date: "2026-08-31" };

const FLOW_ROWS = [
  { source: "Salary", target: "Income", amount: 3200, source_category_id: "cat_salary" },
  { source: "Income", target: "Groceries", amount: 420, target_category_id: "cat_groceries" },
  {
    source: "Income",
    target: "Uncategorized",
    amount: 80,
    target_category_id: "cat_uncategorized",
  },
  { source: "Income", target: "Vioolles", amount: 60, target_category_id: "c_9f2a" },
  { source: "Income", target: "Savings", amount: 2640 },
];

function widgetOf(key: string, dimensions: string[]): ReportTemplateWidget {
  return {
    id: "f1",
    type: "sankey",
    datasource: { key, dimensions, metrics: ["amount"], filters: {} },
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

function draw(
  surface: "paper" | "screen",
  widget: ReportTemplateWidget,
  dataset: Array<Record<string, unknown>>,
) {
  window.localStorage.setItem("balance.locale", "nl");
  return renderWithI18n(
    <GeneratedWidgetVisualization
      widget={widget}
      resolved={answerOf(widget, dataset)}
      period={{ fromDate: PERIOD.from_date, toDate: PERIOD.to_date }}
      surface={surface}
    />,
  ).container;
}

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

describe("a money flow's categories", () => {
  it("are named in Dutch on the sheet, and the planner's own nodes as before", async () => {
    const container = draw("paper", widgetOf("money_flow", ["source", "target"]), FLOW_ROWS);
    const labels = () =>
      Array.from(
        container.querySelectorAll("[data-flow-label], [data-flow-source]"),
        (el) => el.getAttribute("data-flow-label") ?? el.getAttribute("data-flow-source") ?? "",
      );
    await waitFor(() => expect(labels()).toContain(NAMES.cat_groceries));
    expect(labels()).toContain(NAMES.cat_salary);
    expect(labels()).toContain(NAMES.cat_uncategorized);
    expect(labels()).toContain(SERVER.savings);
    expect(labels()).toContain("Vioolles");
    expect(labels().join(" | ")).not.toMatch(ENGLISH);
  });

  it("are named in Dutch in the canvas legend", async () => {
    const container = draw("screen", widgetOf("money_flow", ["source", "target"]), FLOW_ROWS);
    await waitFor(() => expect(container.textContent).toContain(NAMES.cat_groceries));
    expect(container.textContent).toContain(NAMES.cat_salary);
    expect(container.textContent).not.toMatch(ENGLISH);
  });

  it("are named in Dutch in the data appendix", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    const flow = widgetOf("money_flow", ["source", "target"]);
    const { container } = renderWithI18n(
      <ReportPrintDocument
        config={
          {
            layout: [{ widgetId: "f1", x: 0, y: 0, w: 12, h: 5 }],
            widgets: [flow],
          } as unknown as ReportTemplateConfig
        }
        resolvedWidgets={[answerOf(flow, FLOW_ROWS)]}
        templateName="Huishouden"
        templateDescription=""
        fromDate={PERIOD.from_date}
        toDate={PERIOD.to_date}
        generatedAt="2026-09-01T06:12:00"
      />,
    );
    const appendix = () =>
      container.querySelector(".report-print-appendix-table")?.textContent?.trim() ?? "";
    await waitFor(() => expect(appendix()).toContain(NAMES.cat_groceries));
    expect(appendix()).toContain(NAMES.cat_salary);
    expect(appendix()).not.toMatch(ENGLISH);
    // The ids ride beside the names; they are no column of the reader's appendix.
    expect(appendix()).not.toContain("cat_");
  });
});

describe("a flow over months and categories", () => {
  it("names its categories by the id the rows always carried", async () => {
    const container = draw("paper", widgetOf("cashflow_by_category", ["month", "category"]), [
      { month: "2026-08", category: "Groceries", category_id: "cat_groceries", amount: 420 },
      { month: "2026-08", category: "Salary", category_id: "cat_salary", amount: 90 },
    ]);
    const labels = () =>
      Array.from(
        container.querySelectorAll("[data-flow-label]"),
        (el) => el.getAttribute("data-flow-label") ?? "",
      );
    await waitFor(() => expect(labels()).toContain(NAMES.cat_groceries));
    expect(labels()).toContain(NAMES.cat_salary);
  });
});

describe("a category named like the planner's hub", () => {
  it("is its own node, told apart from the hub by its id, and keeps its flow", async () => {
    // The reader's own category "Income" feeds the hub, which the planner also calls Income.
    const container = draw("paper", widgetOf("money_flow", ["source", "target"]), [
      { source: "Income", target: "Income", amount: 2000, source_category_id: "c_named_income" },
      { source: "Salary", target: "Income", amount: 1000, source_category_id: "cat_salary" },
      { source: "Income", target: "Groceries", amount: 500, target_category_id: "cat_groceries" },
      { source: "Income", target: "Retained", amount: 2500 },
    ]);
    const sources = () =>
      Array.from(container.querySelectorAll("[data-flow-source]"), (el) => ({
        label: el.getAttribute("data-flow-source"),
        value: Number(el.getAttribute("data-flow-value")),
      }));
    /* The first paint is English: the Dutch dictionary loads after it (a dynamic import), so the
       nodes are awaited in their Dutch names, not merely their presence. */
    await waitFor(() =>
      expect(sources()).toEqual([
        { label: "Income", value: 2000 },
        { label: NAMES.cat_salary, value: 1000 },
      ]),
    );
    const columns = Array.from(container.querySelectorAll("[data-flow-label]"), (el) =>
      el.getAttribute("data-flow-label"),
    );
    expect(columns).toContain(NAMES.cat_groceries);
    expect(columns).toContain(SERVER.retained);
  });
});
