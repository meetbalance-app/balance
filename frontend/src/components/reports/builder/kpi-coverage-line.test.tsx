/**
 * Her sjabloon 4 kerncijfer, as the page prints it: "312 tegenpartijen · de grootste twintig
 * dekken 61%". The share's arithmetic has its own cases in `kpi-coverage.test.ts`; this file holds
 * the guarded drawer to it — the sentence stands under the count, in the reader's language, and
 * the block's title reaches that language too (it printed its English under a Dutch heading).
 */
import { afterEach, describe, expect, it } from "vitest";

import { renderWithI18n, waitFor } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";

import { GeneratedWidgetVisualization } from "./report-print-document";

afterEach(() => {
  window.localStorage.removeItem("balance.locale");
});

const PERIOD = { fromDate: "2026-08-01", toDate: "2026-08-31" };

/* The preset block, verbatim from `template-presets.ts`, with the one N a four-row ledger can
   say something about. */
const BLOCK: ReportTemplateWidget = {
  id: "b1",
  type: "custom_kpi",
  datasource: {
    key: "top_merchants_by_volume",
    dimensions: ["merchant"],
    metrics: ["amount"],
    filters: { limit: 500 },
  },
  style: {
    title: "Counterparties behind it",
    aggregation: "count",
    format: "number",
    color_mode: "neutral",
    coverage_top: 2,
  },
};

function answer(widget: ReportTemplateWidget): ReportResolvedWidget {
  return {
    widget_id: widget.id,
    widget_type: widget.type,
    datasource_key: widget.datasource!.key,
    dataset: [
      { merchant: "Jumbo", amount: 500 },
      { merchant: "Albert Heijn", amount: 300 },
      { merchant: "NS", amount: 150 },
      { merchant: "Bol", amount: 50 },
    ],
    total_rows: 4,
    question: {
      datasource_key: widget.datasource!.key,
      dimensions: widget.datasource!.dimensions,
      metrics: widget.datasource!.metrics,
      filters: widget.datasource!.filters,
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
      totals: { amount: 1000 },
    },
  };
}

function draw(widget: ReportTemplateWidget) {
  return renderWithI18n(
    <GeneratedWidgetVisualization
      widget={widget}
      resolved={answer(widget)}
      period={PERIOD}
      surface="paper"
    />,
  );
}

describe("the coverage sentence under a counted kerncijfer", () => {
  it("prints the largest N's share of the whole under the count", () => {
    const { container } = draw(BLOCK);
    expect(container.textContent).toContain("4");
    expect(container.querySelector("[data-kpi-coverage]")?.textContent).toBe(
      "the largest 2 cover 80%",
    );
  });

  it("prints no sentence on a block that carries no N, and none under a sum", () => {
    const plain = draw({ ...BLOCK, style: { ...BLOCK.style, coverage_top: undefined } });
    expect(plain.container.querySelector("[data-kpi-coverage]")).toBeNull();
    plain.unmount();
    const summed = draw({ ...BLOCK, style: { ...BLOCK.style, aggregation: "sum" } });
    expect(summed.container.querySelector("[data-kpi-coverage]")).toBeNull();
  });

  it("reads in the reader's language — the sentence and the shipped title alike", async () => {
    /* The provider reads the stored choice before its first paint and loads the dictionary; until
       it lands the block is English, which is what `waitFor` waits out. */
    window.localStorage.setItem("balance.locale", "nl");
    const { container } = draw(BLOCK);
    await waitFor(() =>
      expect(container.querySelector("[data-kpi-coverage]")?.textContent).toBe(
        "de grootste 2 dekken 80%",
      ),
    );
    expect(container.querySelector(".label-micro")?.textContent).toBe(
      "De tegenpartijen daarachter",
    );
  });
});
