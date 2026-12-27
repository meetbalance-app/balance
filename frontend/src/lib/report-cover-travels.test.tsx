/**
 * THE COVER ON THE MAILED ROUTE FOLLOWS HER RULE (her §4: "vanaf drie gecomponeerde pagina's
 * automatisch, daaronder aan/uit") — #1136.
 *
 * Measured 14 September 2026 and parked as A31: the render wrapper stamped `data-report-cover="on"`
 * whenever the report carried no `cover` choice, so a one-page report mailed without a choice went
 * out with a cover the canvas never showed it. The wrapper now counts the composed pages with the
 * same `pagesOf` the canvas uses, over the same config; an answered choice still wins.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateConfig } from "@/lib/types";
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

const ONE_PAGE: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["income", "expense", "net"],
        filters: {},
      },
      style: { title: "Spend by category" },
    },
  ],
  filters: { exclude_account_ids: [], exclude_category_ids: [] },
};

/* Three composed sheets, said explicitly the way the studio saves them — the count the cover rule
   reads is the composed one, never what prints (her ruling of 3 September, §A5). */
const THREE_PAGES: ReportTemplateConfig = { ...ONE_PAGE, pages: [["w1"], [], []] };

function payloadFor(config: ReportTemplateConfig): RenderTemplatePayload {
  return {
    config,
    resolved_widgets: [
      {
        widget_id: "w1",
        widget_type: "table",
        datasource_key: "cashflow_by_category",
        dataset: [{ category: "Groceries", income: 0, expense: 120, net: -120 }],
        question: {
          datasource_key: "cashflow_by_category",
          dimensions: ["category"],
          metrics: ["income", "expense", "net"],
          filters: {},
          from_date: "2026-01-01",
          to_date: "2026-01-31",
          scope: {
            name: "cashflow",
            excludes_internal_transfers: true,
            excludes_duplicates: true,
            excludes_own_counterparties: true,
            excludes_cashflow_excluded_categories: true,
            restricts_accounts: false,
            account_ids: [],
            account_names: [],
          },
        },
      },
    ],
    template_name: "Household report",
    template_description: "",
    from_date: "2026-01-01",
    to_date: "2026-01-31",
    generated_at: "2026-02-15T10:00:00",
    locale: "en",
    fx_estimate_currencies: [],
    filtered: false,
    excluded_names: [],
  };
}

function coverStamp(config: ReportTemplateConfig): string | null {
  const view = renderWithI18n(<ReportTemplatePrint payload={payloadFor(config)} />);
  const carrier = document.getElementById("balance-screen-root");
  if (!carrier) throw new Error("no carrier was rendered — nothing was measured");
  const stamp = carrier.getAttribute("data-report-cover");
  view.unmount();
  return stamp;
}

describe("the cover on the mailed route, when nobody chose", () => {
  it("stays off a one-page report — the canvas would show none", () => {
    expect(coverStamp(ONE_PAGE)).toBe("off");
  });

  it("comes on from three composed pages, counted the way the canvas counts", () => {
    expect(coverStamp(THREE_PAGES)).toBe("on");
  });

  it("still follows an answered choice over the count, both ways", () => {
    expect(coverStamp({ ...ONE_PAGE, cover: true })).toBe("on");
    expect(coverStamp({ ...THREE_PAGES, cover: false })).toBe("off");
  });
});
