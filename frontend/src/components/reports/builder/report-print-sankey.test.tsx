/**
 * A sankey says what it did not draw, and the number is true.
 *
 * THE DEFECT, AND WHY IT WAS WORSE THAN SILENCE. The widget cuts three times — flows at 24, legend
 * ranks at 8, and each side's printed list at 5 — and only the last one printed a number. It
 * counted against the list it had already been cut from, so `+N more` was
 * `min(n, 8) − min(n, 5)`: **never more than +3**, whatever the data held. A household with forty
 * counterparties saw five names and was told there were three more.
 *
 * A stille cap leaves the reader not knowing. A cap that states a number too small hands them an
 * answer they will trust. This section exists to make figures checkable; that was one that was not.
 *
 * IT FIRES ON SHIPPED WORK. Four of the five sankey presets, and every sankey added by hand, use
 * `cashflow_by_category` over month × category — which has no top-N cap of its own. Twelve months
 * against forty categories is 480 flows into a cap of 24.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { GeneratedWidgetVisualization } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "s1", x: 0, y: 0, w: 12, h: 6 }],
  widgets: [
    {
      id: "s1",
      type: "sankey",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["counterparty", "category"],
        metrics: ["amount"],
        filters: {},
      },
      style: { title: "Where the money went" },
    },
  ],
};

/** Forty distinct sources into one category — the shape four shipped presets produce. */
const FORTY_SOURCES = Array.from({ length: 40 }, (_, i) => ({
  counterparty: `Counterparty ${String(i + 1).padStart(2, "0")}`,
  category: "Groceries",
  amount: 1000 - i * 10,
}));

function renderSankey(dataset: Array<Record<string, unknown>>) {
  const resolved: ReportResolvedWidget[] = [
    {
      widget_id: "s1",
      widget_type: "sankey",
      datasource_key: "cashflow_by_category",
      dataset,
    },
  ];
  /* THE SCREEN'S SURFACE, since her paper answer of 27 August. The printed report draws her money
     flow — a bar and its steles — and no sankey at all, so rendering the whole document here would
     look for a legend that surface no longer has. The sankey is shipped and unchanged on the
     canvas, and that is where this rule has to hold. */
  return renderWithI18n(
    <GeneratedWidgetVisualization
      widget={CONFIG.widgets[0]!}
      resolved={resolved[0]}
      period={{ fromDate: "2026-01-01", toDate: "2026-01-31" }}
    />,
  );
}

describe("a sankey names what it left out", () => {
  it("counts the missing names against all of them, not against its own cap", () => {
    const { container } = renderSankey(FORTY_SOURCES);
    const omitted = container.querySelector("[data-legend-omitted]");
    if (!omitted) throw new Error("no legend remainder rendered — nothing was measured");
    // Forty sources, five listed. The old arithmetic could not exceed 3 whatever the input, so
    // asserting the exact 35 is the whole point: a bound like /\d+ more/ would have passed then.
    expect(omitted.getAttribute("data-legend-omitted")).toBe("35");
    expect(omitted.textContent).toContain("35");
  });

  it("says how many flows the bands actually account for", () => {
    const { container } = renderSankey(FORTY_SOURCES);
    const flows = container.querySelector("[data-flows-omitted]");
    if (!flows) throw new Error("no flow caption rendered");
    // Forty folded flows, twenty-four drawn.
    expect(flows.getAttribute("data-flows-omitted")).toBe("16");
    expect(flows.textContent).toContain("24");
    expect(flows.textContent).toContain("40");
  });

  it("says nothing when the picture is the whole picture", () => {
    // The other half: a remainder that always renders is not a remainder. Three sources, all
    // drawn, all listed.
    const { container } = renderSankey(FORTY_SOURCES.slice(0, 3));
    expect(container.querySelector("[data-legend-omitted]")).toBeNull();
    expect(container.querySelector("[data-flows-omitted]")).toBeNull();
  });
});
