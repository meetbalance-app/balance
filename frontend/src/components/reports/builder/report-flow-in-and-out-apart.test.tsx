/**
 * THE HOUSEHOLD FLOW SHOWS IN AND OUT APART, PER CATEGORY (#1686, the owner's decision of 1
 * October 2026).
 *
 * The planner netted each category, so € 75 in and € 156.90 out printed "Uncategorized € 81.90"
 * alone. It now sends a category that both received and spent to both sides of the hub, each end
 * with the category's id. The sheet keyed a category's node on that id alone, so the two ends were
 * ONE node: a "pivot", which the flow leaves out of both columns as if it were the hub, and on the
 * screen a loop through the hub, which a Sankey cannot draw. A category's node is its id AT ITS END
 * now, so it stands in the income column with what came in and in the other with what went out.
 */
import { waitFor } from "@testing-library/react";
import { beforeAll, describe, expect, it } from "vitest";

import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";
import en from "@/lib/i18n/messages/en.json";
import { renderWithI18n } from "@/test/render";

import { GeneratedWidgetVisualization } from "./report-print-document";

const NAME = en.categoryNames.cat_uncategorized;
const PERIOD = { from_date: "2026-06-01", to_date: "2026-06-30" };

/** What `_dataset_money_flow` now answers for € 75 in and € 156.90 out, both uncategorised. */
const ROWS = [
  {
    source: "Uncategorized",
    target: "Income",
    amount: 75,
    source_category_id: "cat_uncategorized",
  },
  {
    source: "Income",
    target: "Uncategorized",
    amount: 156.9,
    target_category_id: "cat_uncategorized",
  },
  { source: "Drawdown", target: "Income", amount: 81.9 },
];

const WIDGET = {
  id: "f1686",
  type: "sankey",
  datasource: {
    key: "money_flow",
    dimensions: ["source", "target"],
    metrics: ["amount"],
    filters: {},
  },
  style: { title: "" },
} as unknown as ReportTemplateWidget;

const RESOLVED = {
  widget_id: WIDGET.id,
  widget_type: WIDGET.type,
  datasource_key: "money_flow",
  total_rows: ROWS.length,
  question: {
    ...PERIOD,
    datasource_key: "money_flow",
    dimensions: ["source", "target"],
    metrics: ["amount"],
    filters: {},
  },
  dataset: ROWS,
} as unknown as ReportResolvedWidget;

function draw(surface: "paper" | "screen") {
  window.localStorage.setItem("balance.locale", "en");
  return renderWithI18n(
    <GeneratedWidgetVisualization
      widget={WIDGET}
      resolved={RESOLVED}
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

describe("the household flow on paper", () => {
  it("shows € 75 in the income column and € 156.90 in the other, for one category", async () => {
    const container = draw("paper");

    await waitFor(() => expect(container.querySelector("[data-flow-source]")).not.toBeNull());
    const came = container.querySelector(`[data-flow-source="${NAME}"]`);
    const went = container.querySelector(`[data-flow-label="${NAME}"]`);
    expect(came?.getAttribute("data-flow-value")).toBe("75");
    expect(went?.getAttribute("data-flow-value")).toBe("156.9");
    // The drawdown still closes the hub, on the income side where it arrives.
    expect(
      container.querySelector('[data-flow-source="Drawdown"]')?.getAttribute("data-flow-value"),
    ).toBe("81.9");
  });
});

describe("the household flow on the screen", () => {
  it("lists the category in both legends, and the render survives it", async () => {
    const container = draw("screen");

    await waitFor(() => expect(container.querySelectorAll(".report-sankey-side")).toHaveLength(2));
    const [left, right] = Array.from(container.querySelectorAll(".report-sankey-side"));
    expect(left?.textContent).toContain(NAME);
    expect(right?.textContent).toContain(NAME);
  });
});
