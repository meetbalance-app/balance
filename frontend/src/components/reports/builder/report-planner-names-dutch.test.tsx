/**
 * THE PLANNER'S OWN NAMES IN THE READER'S LANGUAGE (#1683), one test per place.
 *
 * The planner names what it makes up itself in English — a flow's hub `Income`, its `Drawdown`,
 * the `Uncategorized` of a ledger nobody has sorted — and the name is the key the dictionary holds
 * it under (`reports.builderUi.serverLabel.<slug>`; a category row also carries its id for
 * `categoryNames.<id>`). The flow and the statement on the sheet printed the translation; the
 * shelf tile and the data appendix printed the stored English, measured on a Dutch instance on
 * 25 September 2026 (the re-measurement of #1538). The rows here are that instance's day one: € 75
 * in and € 156,90 out, all of it uncategorised. The properties panel already named its fields from
 * the dictionary (its English map is only the fallback for a key no locale holds); its test holds
 * that.
 */
import { waitFor } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";
import nl from "@/lib/i18n/messages/nl.json";
import { renderWithI18n } from "@/test/render";

import { ReportPrintDocument } from "./report-print-document";
import { widgetQuestion } from "./resolution-scope";
import { TemplateLibrary } from "./template-library";
import { TemplatePortrait } from "./template-portrait";
import { WidgetPropertiesPanel } from "./widget-properties-panel";

const ENGLISH = /\b(Income|Drawdown|Uncategori[sz]ed)\b/;
const SERVER = nl.reports.builderUi.serverLabel;

const PERIOD = { from_date: "2026-09-01", to_date: "2026-09-25" };

const FLOW = {
  key: "money_flow",
  dimensions: ["source", "target"],
  metrics: ["amount"],
};
const FLOW_ROWS = [
  { source: "Income", target: "Uncategorized", amount: 81.9 },
  { source: "Drawdown", target: "Income", amount: 81.9 },
];

const SPEND = { key: "top_categories_by_spend", dimensions: ["category"], metrics: ["expense"] };
const SPEND_ROWS = [
  { category: "Uncategorized", category_id: "cat_uncategorized", expense: 156.9 },
];

const STATEMENT = { key: "profit_loss", dimensions: ["line"], metrics: ["amount"] };
const STATEMENT_ROWS = [
  { group: "income", kind: "line", label: "Uncategorized", amount: 75, signed: false },
  { group: "income", kind: "total", label: "Total income", amount: 75, signed: false },
];

function widgetOf(id: string, type: string, datasource: object): ReportTemplateWidget {
  return {
    id,
    type,
    datasource: { ...datasource, filters: {} },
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

function dutch() {
  window.localStorage.setItem("balance.locale", "nl");
}

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

describe("on the shelf", () => {
  it("names the flow's nodes and the uncategorised share in Dutch", async () => {
    dutch();
    const flow = widgetOf("w1", "sankey", FLOW);
    const spend = widgetOf("w1", "pie", SPEND);
    const { container } = renderWithI18n(
      <TemplateLibrary
        items={[
          { id: "t1", name: "Stroom", description: "", builtin: true, leadWidget: flow },
          { id: "t2", name: "Patroon", description: "", builtin: true, leadWidget: spend },
        ]}
        activeId="t1"
        onSelect={vi.fn()}
        onStartBlank={vi.fn()}
        leadAnswers={
          new Map([
            [widgetQuestion(flow), answerOf(flow, FLOW_ROWS)],
            [widgetQuestion(spend), answerOf(spend, SPEND_ROWS)],
          ])
        }
        leadKeyOf={widgetQuestion}
      />,
    );
    const tiles = () =>
      Array.from(container.querySelectorAll("[data-template-preview]"), (tile) => tile.textContent)
        .join(" | ")
        .trim();
    /* The dictionary lands after the first paint; the shelf's own Dutch line says it has. */
    await waitFor(() =>
      expect(container.textContent).toContain(nl.reports.builderUi.templateWaitingForData),
    );
    expect(tiles()).toContain(SERVER.drawdown);
    expect(tiles()).toContain(SERVER.income);
    expect(tiles()).toContain(nl.categoryNames.cat_uncategorized);
    expect(tiles()).not.toMatch(ENGLISH);
  });

  it("spells a month the way the sheet does, the one spelling of a cell being shared", () => {
    const trend = widgetOf("w1", "table", {
      key: "income_vs_expense_trend",
      dimensions: ["month"],
      metrics: ["net"],
    });
    const { container } = renderWithI18n(
      <TemplatePortrait
        widget={trend}
        resolved={answerOf(trend, [
          { month: "2026-08", net: 100 },
          { month: "2026-09", net: 200 },
        ])}
      />,
    );
    expect(container.textContent).not.toContain("2026-08");
    expect(container.textContent).toContain("2026");
  });
});

describe("in the properties panel", () => {
  it.each([
    ["sankey", FLOW],
    ["bar", { key: "income_vs_expense_trend", dimensions: ["month"], metrics: ["income"] }],
  ])("names the fields of a %s in Dutch", async (type, datasource) => {
    dutch();
    const { container } = renderWithI18n(
      <WidgetPropertiesPanel
        widget={widgetOf("w1", type, datasource)}
        onChange={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    await waitFor(() => expect(container.textContent).toContain(nl.reports.builderUi.fieldTitle));
    expect(container.textContent).not.toMatch(ENGLISH);
  });

  it("offers the income metric under its Dutch name", async () => {
    dutch();
    const { container } = renderWithI18n(
      <WidgetPropertiesPanel
        widget={widgetOf("w1", "bar", {
          key: "income_vs_expense_trend",
          dimensions: ["month"],
          metrics: ["income"],
        })}
        onChange={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    await waitFor(() =>
      expect(container.textContent).toContain(nl.reports.builderUi.fieldLabel.income),
    );
  });
});

describe("in the data appendix", () => {
  it("prints the flow's nodes and a statement's lines in Dutch", async () => {
    dutch();
    const flow = widgetOf("f1", "sankey", FLOW);
    const statement = widgetOf("s1", "statement", STATEMENT);
    const { container } = renderWithI18n(
      <ReportPrintDocument
        config={
          {
            layout: [
              { widgetId: "f1", x: 0, y: 0, w: 12, h: 5 },
              { widgetId: "s1", x: 0, y: 5, w: 12, h: 5 },
            ],
            widgets: [flow, statement],
          } as unknown as ReportTemplateConfig
        }
        resolvedWidgets={[answerOf(flow, FLOW_ROWS), answerOf(statement, STATEMENT_ROWS)]}
        templateName="Huishouden"
        templateDescription=""
        fromDate={PERIOD.from_date}
        toDate={PERIOD.to_date}
        generatedAt="2026-09-25T21:00:00"
      />,
    );
    const appendix = () =>
      container.querySelector(".report-page-appendix")?.textContent?.trim() ?? "";
    await waitFor(() => expect(appendix()).toContain(nl.reports.builderUi.dataAppendixTitle));
    expect(appendix()).toContain(SERVER.drawdown);
    expect(appendix()).toContain(SERVER.income);
    expect(appendix()).toContain(SERVER.uncategorized);
    expect(appendix()).toContain(SERVER.total_income);
    expect(appendix()).not.toMatch(ENGLISH);
  });
});
