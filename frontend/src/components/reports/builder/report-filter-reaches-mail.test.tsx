/**
 * HER §23 ON THE MAILED ROUTE: "one line on page 1 and one word in every footer" — and her
 * accounts line (§4, 4 September: with a cover the line is on the cover).
 *
 * Measured 13 September (status readers, §23 row 77, §24 row 89): a scheduled send of a filtered
 * report arrived with every figure narrowed and no line saying so, no `gefilterd` on any page and
 * no accounts line — the canvas draws all three, and the mailed route mounts the shared print
 * document, which draws none. The render page now hands them to the finisher off the DOM, the way
 * the cover's own words travel.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import {
  buildCoverHtml,
  buildPrintCss,
  parseLabels,
  type ReportMeta,
} from "@/lib/report-pdf-finish";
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

const CONFIG: ReportTemplateConfig = {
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
  filters: { exclude_account_ids: ["acc_out"], exclude_category_ids: [] },
};

const PAYLOAD: RenderTemplatePayload = {
  config: CONFIG,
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
          restricts_accounts: true,
          account_ids: ["acc_kept"],
          account_names: ["Current account"],
        },
      },
    },
  ],
  template_name: "Household report",
  template_description: "A complete household story",
  from_date: "2026-01-01",
  to_date: "2026-01-31",
  generated_at: "2026-02-15T10:00:00",
  locale: "en",
  fx_estimate_currencies: [],
  filtered: true,
  excluded_names: ["Business account"],
};

function exportRoot(): HTMLElement {
  const root = document.getElementById("report-builder-print-target");
  if (!root) throw new Error("no export root was rendered — nothing was measured");
  return root;
}

const META: ReportMeta = {
  template: "Household report",
  generatedAt: "2026-02-15 10:00",
  title: "Household report",
  subtitle: "",
  period: "1 – 31 January 2026",
  domain: "balance.local",
  fxEstimate: "",
  cover: "",
  paper: "a4",
  widgets: [{ title: "Spend by category" }],
  labels: {},
};

describe("a filtered report mailed headless", () => {
  it("says so on the page the finisher reads, and names its accounts", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={PAYLOAD} />);
    const root = exportRoot();
    expect(root.querySelector(".report-cover-filter")?.textContent, "the full line, once").toBe(
      "Filter: without Business account",
    );
    expect(
      root.querySelector(".report-cover-filtered")?.textContent,
      "the word the footer prints",
    ).toBe("filtered");
    const accounts = root.querySelector(".report-cover-accounts");
    expect(accounts?.textContent, "the accounts every figure was counted over").toBe(
      "Current account",
    );
    expect(accounts?.getAttribute("data-label")).toBe("Accounts in this report");
    view.unmount();
  });

  it("draws none of it for the neutral report", () => {
    const view = renderWithI18n(
      <ReportTemplatePrint
        payload={{
          ...PAYLOAD,
          filtered: false,
          excluded_names: [],
          resolved_widgets: [{ ...PAYLOAD.resolved_widgets[0]!, question: undefined }],
        }}
      />,
    );
    const root = exportRoot();
    expect(root.querySelector(".report-cover-filter")).toBeNull();
    expect(root.querySelector(".report-cover-filtered")).toBeNull();
    expect(root.querySelector(".report-cover-accounts")).toBeNull();
    view.unmount();
  });

  it("reaches the cover and every footer through the finisher", () => {
    const cover = buildCoverHtml({
      ...META,
      filterLine: "Filter: without Business account",
      accounts: "Current account",
      accountsLabel: "Accounts in this report",
    });
    expect(cover).toContain("Filter: without Business account");
    expect(cover).toContain("Accounts in this report");
    expect(cover).toContain("Current account");
    expect(buildCoverHtml(META), "the neutral cover carries neither").not.toMatch(
      /cover-filter|cover-accounts/,
    );

    const css = buildPrintCss({ ...META, filtered: "filtered" }, parseLabels({}));
    expect(css, "her one word, in the running footer of every page").toContain(
      "balance.local · filtered",
    );
    expect(buildPrintCss(META, parseLabels({}))).not.toContain("· filtered");
  });
});
