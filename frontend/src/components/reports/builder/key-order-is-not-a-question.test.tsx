/**
 * Key order is not a question (rule 33).
 *
 * The comparison that decides whether a block REFUSES sorts both sides — the config's filters and
 * the stamped question's — so `{exclude_internal, limit}` and `{limit, exclude_internal}` are one
 * filter set, not two. The reorder is real: `withSparklineSeries` deletes `category_id` and
 * writes it back, which moves the key to the end of the object. Without the sort on the answered
 * side a reader gets a refusal over figures that were right, on the surface every scheduled PDF
 * is printed from; and a comparison that stopped reading filter VALUES would draw one question's
 * figures under another's heading — so the real change is held here beside the re-order.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { widgetAnswerState } from "./resolution-scope";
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

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

/** The pair the properties panel writes on a datasource change, in the order it writes them. */
const PANEL_ORDER = { exclude_internal: true, limit: 200 };
/** The same set once a key has been deleted and written back: last, not first. */
const REVERSED = { limit: 200, exclude_internal: true };
/** A real change under the reversed keys: the VALUE moved, not just the position. */
const CHANGED = { limit: 200, exclude_internal: false };

/** What the reader is asking for: one table, one metric, these filters in this order. */
function askedWith(filters: Record<string, unknown>): ReportTemplateConfig {
  return {
    layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
    widgets: [
      {
        id: "w1",
        type: "table",
        datasource: {
          key: "income_vs_expense_trend",
          dimensions: ["month"],
          metrics: ["net"],
          filters,
        },
        style: { title: "Net result" },
      },
    ],
  };
}

/** What the backend stamped: the same window and metric, its filters in THIS order, one row. */
function answeredWith(filters: Record<string, unknown>): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "income_vs_expense_trend",
      question: {
        datasource_key: "income_vs_expense_trend",
        dimensions: ["month"],
        metrics: ["net"],
        filters,
        from_date: PERIOD.fromDate,
        to_date: PERIOD.toDate,
      },
      dataset: [{ month: "2026-01", net: 1710 }],
    },
  ];
}

/* THE HEADLESS PAGE, not `ReportPrintDocument` bare: it is the surface a scheduled PDF is printed
   from, and the one place a wrong refusal reaches a reader who cannot click to ask again. */
function renderHeadless(config: ReportTemplateConfig, resolved: ReportResolvedWidget[]) {
  const payload: RenderTemplatePayload = {
    config,
    resolved_widgets: resolved,
    template_name: "Board pack",
    template_description: "A complete household story",
    from_date: PERIOD.fromDate,
    to_date: PERIOD.toDate,
    generated_at: "2026-02-15T10:00:00",
    locale: "en",
  };
  return renderWithI18n(<ReportTemplatePrint payload={payload} />);
}

function printRoot(): HTMLElement {
  const root = document.getElementById("report-builder-print-target");
  if (!root) throw new Error("the headless page mounted no print target at all");
  return root;
}

/* SCOPED TO THE PRINT TARGET, not to `document.body`: the headless page injects a `<style>` block
   whose text is a body text node with digits of its own. Separators stripped, because the figure
   prints as "1,710.00" and a search for "1710" in the raw text could never find it. */
const digitsOf = (el: HTMLElement) => (el.textContent ?? "").replace(/[.,\s\u00a0]/g, "");

describe("a stamped question whose filter keys came back in another order", () => {
  it.each([
    { name: "panel order asked, reversed stamped", asked: PANEL_ORDER, stamped: REVERSED },
    { name: "reversed asked, panel order stamped", asked: REVERSED, stamped: PANEL_ORDER },
  ])("draws the figure it was asked for ($name)", ({ asked, stamped }) => {
    /* THE FIXTURE GUARD. The two objects must serialise DIFFERENTLY, or this case passes against
       a comparison that never sorts. */
    expect(JSON.stringify(asked), "the fixture must differ as naive strings").not.toBe(
      JSON.stringify(stamped),
    );

    const view = renderHeadless(askedWith(asked), answeredWith(stamped));
    const root = printRoot();
    /* THE ANTI-VACUITY GUARD. A page that rendered nothing at all would satisfy the null check. */
    expect(root.getAttribute("data-report-template"), "the page rendered").toBe("Board pack");
    expect(
      root.querySelector("[data-widget-refused]"),
      "a re-ordered object is not a changed question; the block must not refuse",
    ).toBeNull();
    expect(digitsOf(root), "and the figure it was asked for is on the page").toContain("1710");
    view.unmount();
  });

  it("still refuses a changed value under the reversed keys, so the two above are about order", () => {
    /* THE NEGATIVE CONTROL. A comparison that stopped reading filters altogether would pass both
       cases above; this one says the values are still compared. */
    const view = renderHeadless(askedWith(PANEL_ORDER), answeredWith(CHANGED));
    const root = printRoot();
    expect(root.getAttribute("data-report-template"), "the page rendered").toBe("Board pack");
    expect(
      root.querySelector('[data-widget-refused="question-changed"]'),
      "a changed filter value is a changed question, by its exact reason",
    ).not.toBeNull();
    expect(digitsOf(root), "and the other question's figure stays off the page").not.toContain(
      "1710",
    );
    view.unmount();
  });
});

/* The unit the page above renders through. `widgetQuestion` (the ASKED side) is pinned in
   resolution-scope.test.ts; the ANSWERED side sorts the stamped question a second time, and nothing
   held that second sort on its own. */
describe("the comparison on the answered side", () => {
  it("answers when only the key order differs, and goes stale when a value does", () => {
    const widget = askedWith(PANEL_ORDER).widgets[0]!;
    expect(JSON.stringify(PANEL_ORDER)).not.toBe(JSON.stringify(REVERSED));
    expect(widgetAnswerState(widget, answeredWith(REVERSED)[0], PERIOD)).toBe("answers");
    expect(widgetAnswerState(widget, answeredWith(CHANGED)[0], PERIOD)).toBe("stale");
  });
});
