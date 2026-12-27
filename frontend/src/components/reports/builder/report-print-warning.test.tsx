/**
 * The planner's reason for a refused block reaches the mailed PDF (#788 rule 65).
 *
 * THE GAP. The planner answers per block and reports per block: a datasource it cannot scope, or a
 * metric it never knew, comes back as an EMPTY dataset plus one line ending in `(widget_id=…)`.
 * On the canvas that line takes the chart's place (`data-canvas-warning`, her ruling of 28 August).
 * The scheduled send renders the same report from `ReportTemplatePrint` over a stored payload —
 * and that payload carried every key but the warnings, so the same block on paper printed "No
 * payments in this period": an answer about the reader's money for a question that was never
 * asked. The backend half (the payload carries `warnings`) is repaired on this branch; this is
 * the sheet's half, which lives in the money-guarded print document and lands by applyscript.
 *
 * LANDED: APPLY-788 repaired the sheet and turned these from `it.fails` into `it` (the #1116
 * contract).
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const untilApplyscript788 = it;

const CONFIG: ReportTemplateConfig = {
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 6, h: 4 },
    { widgetId: "w2", x: 6, y: 0, w: 6, h: 4 },
  ],
  widgets: [
    {
      id: "w1",
      type: "bar",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["gold"],
        filters: {},
      },
      style: { title: "A metric nobody has" },
    },
    {
      id: "w2",
      type: "bar",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "An empty month" },
    },
  ],
};

/* THE PLANNER'S OWN WORDS, in the shape `report_planner.py` writes them and `warningsByWidget`
   reads them: the reason, then the owner in brackets at the end. */
const REASON = "Metric 'gold' is not supported by datasource 'cashflow_by_category'";

function resolvedEmpty(id: string): ReportResolvedWidget {
  return {
    widget_id: id,
    widget_type: "bar",
    datasource_key: "cashflow_by_category",
    dataset: [],
    total_rows: 0,
    empty_reason: "no_rows",
    question: {
      datasource_key: "cashflow_by_category",
      dimensions: ["category"],
      metrics: id === "w1" ? ["gold"] : ["expense"],
      filters: {},
      from_date: "2026-01-01",
      to_date: "2026-01-31",
      scope: null,
    },
  } as unknown as ReportResolvedWidget;
}

function payloadWith(warnings: string[]): RenderTemplatePayload {
  return {
    config: CONFIG,
    resolved_widgets: [resolvedEmpty("w1"), resolvedEmpty("w2")],
    template_name: "Board pack",
    template_description: "",
    from_date: "2026-01-01",
    to_date: "2026-01-31",
    generated_at: "2026-02-15T10:00:00",
    locale: "en",
    warnings,
  } as RenderTemplatePayload;
}

function printRoot(): HTMLElement {
  const root = document.getElementById("report-builder-print-target");
  if (!root) throw new Error("the headless page mounted no print target at all");
  return root;
}

describe("a refused block on the mailed route says why, in the planner's words", () => {
  untilApplyscript788(
    "draws the warning where the chart would have been, on that block only",
    () => {
      const view = renderWithI18n(
        <ReportTemplatePrint payload={payloadWith([`${REASON} (widget_id=w1)`])} />,
      );
      const root = printRoot();
      expect(root.getAttribute("data-report-template"), "anti-vacuity").toBe("Board pack");

      const warned = root.querySelector<HTMLElement>('[data-print-warning="w1"]');
      expect(warned, "the block the planner named carries its reason").not.toBeNull();
      expect(warned?.textContent, "in the planner's own words, without the owner tag").toContain(
        REASON,
      );
      expect(warned?.textContent).not.toContain("widget_id");

      /* THE NEIGHBOUR IS AN EMPTY PERIOD, and keeps saying so: the reason belongs to one block. */
      expect(root.querySelector('[data-print-warning="w2"]')).toBeNull();
      expect(root.textContent).toContain("No payments in this period");
      view.unmount();
    },
  );

  untilApplyscript788("never says 'no payments' about a block that was refused", () => {
    const view = renderWithI18n(
      <ReportTemplatePrint
        payload={{
          ...payloadWith([`${REASON} (widget_id=w1)`]),
          resolved_widgets: [resolvedEmpty("w1")],
          config: { ...CONFIG, layout: [CONFIG.layout[0]!], widgets: [CONFIG.widgets[0]!] },
        }}
      />,
    );
    const root = printRoot();
    expect(root.querySelector('[data-print-warning="w1"]')).not.toBeNull();
    expect(
      root.textContent,
      "an empty-period sentence would be an answer to a question never asked",
    ).not.toContain("No payments in this period");
    view.unmount();
  });
});
