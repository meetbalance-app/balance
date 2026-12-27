/**
 * What a block could not measure stands under its head on both surfaces a report is printed from
 * (#2008): the canvas, which the download and the share are scraped from, and the headless page a
 * scheduled send renders. `block-caveats.test.ts` holds the sentences; this holds where they stand.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";

import { LayoutGridCanvas } from "./layout-grid-canvas";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-06-01", toDate: "2026-06-30" };

const BALANCE = {
  key: "balance_statement",
  dimensions: ["line"],
  metrics: ["amount"],
  filters: {},
};
const FLOW = {
  key: "money_flow",
  dimensions: ["source", "target"],
  metrics: ["amount"],
  filters: {},
};

const CONFIG: ReportTemplateConfig = {
  pages: [["w1", "w2"]],
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "w2", x: 0, y: 4, w: 12, h: 4 },
  ],
  widgets: [
    { id: "w1", type: "statement", datasource: BALANCE, style: { title: "Balance" } },
    { id: "w2", type: "sankey", datasource: FLOW, style: { title: "Flow" } },
  ],
};

function answer(
  id: string,
  type: string,
  datasource: typeof BALANCE | typeof FLOW,
  dataset: Array<Record<string, unknown>>,
): ReportResolvedWidget {
  return {
    widget_id: id,
    widget_type: type,
    datasource_key: datasource.key,
    dataset,
    total_rows: dataset.length,
    question: {
      datasource_key: datasource.key,
      dimensions: datasource.dimensions,
      metrics: datasource.metrics,
      filters: datasource.filters,
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
    },
  };
}

const RESOLVED: ReportResolvedWidget[] = [
  answer("w1", "statement", BALANCE, [
    { group: "asset", kind: "line", label: "Crypto", amount: 0, flags: ["crypto_never_valued"] },
    { group: "asset", kind: "total", label: "Total assets", amount: 0 },
    { group: "result", kind: "total", label: "Net worth", amount: 0 },
  ]),
  answer("w2", "sankey", FLOW, [
    { source: "Wages", target: "Income", amount: 3000, source_category_id: "cat_9f2a" },
    { source: "Income", target: "Rent", amount: 1000, target_category_id: "cat_7b1c" },
    { source: "Income", target: "Groceries", amount: null, target_category_id: "cat_groceries" },
  ]),
];

const SENTENCES = [
  "A crypto wallet that has never synced counts as 0 here until its first sync.",
  "Not in the flow, for want of an exchange rate: Groceries",
];

function caveats(): string[] {
  return Array.from(document.querySelectorAll("[data-block-caveat]")).map(
    (node) => node.textContent ?? "",
  );
}

describe("what a block could not measure, on paper (#2008)", () => {
  it("stands under the block's head on the canvas", () => {
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={CONFIG}
        resolvedWidgets={RESOLVED}
        period={PERIOD}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    expect(caveats()).toEqual(SENTENCES);
    view.unmount();
  });

  it("stands under the block's head on the page a scheduled send renders", () => {
    const payload: RenderTemplatePayload = {
      config: CONFIG,
      resolved_widgets: RESOLVED,
      template_name: "Household report",
      template_description: "",
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
      generated_at: null,
      locale: "en",
    };
    const view = renderWithI18n(<ReportTemplatePrint payload={payload} />);
    expect(caveats()).toEqual(SENTENCES);
    view.unmount();
  });

  /* A withheld INCOME leg is off the drawing, so `Total in` over the drawn legs would be a sum of
     the measured part printed as the whole: the total is withheld too. A withheld expense leg
     (RESOLVED's Groceries) leaves the income side whole, and its total stands. */
  const INCOME_WITHHELD: ReportResolvedWidget[] = [
    RESOLVED[0]!,
    answer("w2", "sankey", FLOW, [
      { source: "Wages", target: "Income", amount: 3000, source_category_id: "cat_9f2a" },
      { source: "Dubai pay", target: "Income", amount: null, source_category_id: "cat_dubai" },
      { source: "Income", target: "Rent", amount: 1000, target_category_id: "cat_7b1c" },
    ]),
  ];

  function totalIn(resolved: ReportResolvedWidget[], route: "canvas" | "mailed"): string | null {
    const view =
      route === "canvas"
        ? renderWithI18n(
            <LayoutGridCanvas
              config={CONFIG}
              resolvedWidgets={resolved}
              period={PERIOD}
              selectedWidgetId={null}
              onSelect={vi.fn()}
              onReorder={vi.fn()}
              onDelete={vi.fn()}
            />,
          )
        : renderWithI18n(
            <ReportTemplatePrint
              payload={{
                config: CONFIG,
                resolved_widgets: resolved,
                template_name: "Household report",
                template_description: "",
                from_date: PERIOD.fromDate,
                to_date: PERIOD.toDate,
                generated_at: null,
                locale: "en",
              }}
            />,
          );
    const text =
      document.querySelector(".report-paper-flow [data-ledger-total]")?.textContent ?? null;
    view.unmount();
    return text;
  }

  it.each(["canvas", "mailed"] as const)(
    "withholds Total in beside an income leg it did not measure (%s)",
    (route) => {
      expect(totalIn(INCOME_WITHHELD, route)).toBe("Total in—");
      expect(totalIn(RESOLVED, route)).toBe("Total in€3,000.00");
    },
  );

  it("says nothing on a block whose rows answer another question", () => {
    const stale = RESOLVED.map((widget) => ({
      ...widget,
      question: { ...widget.question!, from_date: "2025-01-01" },
    }));
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={CONFIG}
        resolvedWidgets={stale}
        period={PERIOD}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    expect(caveats()).toEqual([]);
    view.unmount();
  });
});
