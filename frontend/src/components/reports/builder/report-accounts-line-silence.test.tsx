/**
 * The cover says nothing unless the accounts line is true of EVERY block (#658, rule 3).
 *
 * `cover-scope.test.ts` proves the four refusals on the pure function, and
 * `report-accounts-line-place.test.tsx` proves which sheet draws the line when every block agrees.
 * Neither renders a report whose blocks DISAGREE — so a render site that reads the first block's
 * scope instead of `coveredAccounts` keeps both green while the cover names an account one block
 * never counted, which is the #658 defect back with its unit test still passing.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig, ReportWidgetScope } from "@/lib/types";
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

const PERIOD = { fromDate: "2026-08-01", toDate: "2026-08-31" };
/** What the line reads when it stands: both names, joined the way every render site joins them. */
const NAMES = "Betaalrekening · Spaarrekening";

const CASHFLOW: ReportWidgetScope = {
  name: "cashflow",
  excludes_internal_transfers: true,
  excludes_duplicates: true,
  excludes_own_counterparties: true,
  excludes_cashflow_excluded_categories: true,
  restricts_accounts: true,
  account_ids: ["acc_1", "acc_2"],
  account_names: ["Betaalrekening", "Spaarrekening"],
};

const DATASOURCE = {
  key: "cashflow_by_category",
  dimensions: ["category"],
  metrics: ["net"],
  filters: {},
};

/** Two blocks, one per sheet — `pages` IS the assignment (as in report-accounts-line-place). */
const CONFIG: ReportTemplateConfig = {
  pages: [["w1"], ["w2"]],
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "w2", x: 0, y: 4, w: 12, h: 4 },
  ],
  widgets: [
    { id: "w1", type: "table", datasource: DATASOURCE, style: { title: "Block 1" } },
    { id: "w2", type: "table", datasource: DATASOURCE, style: { title: "Block 2" } },
  ],
};

/** `undefined` = a payload from before the stamp; `null` = a figure that reads no transaction. */
function answers(
  second: ReportWidgetScope | null | undefined,
  first: ReportWidgetScope = CASHFLOW,
): ReportResolvedWidget[] {
  return [first, second].map((scope, i) => ({
    widget_id: `w${i + 1}`,
    widget_type: "table",
    datasource_key: DATASOURCE.key,
    dataset: [{ category: "Groceries", net: -120 }],
    question:
      scope === undefined
        ? undefined
        : {
            datasource_key: DATASOURCE.key,
            dimensions: DATASOURCE.dimensions,
            metrics: DATASOURCE.metrics,
            filters: DATASOURCE.filters,
            from_date: PERIOD.fromDate,
            to_date: PERIOD.toDate,
            scope,
          },
  }));
}

/** One row per refusal — each a different way the sentence stops being true of every block. */
const REFUSALS = [
  {
    label: "two blocks under different scopes",
    resolved: answers({ ...CASHFLOW, name: "spend" }),
  },
  {
    label: "the same scope over different accounts",
    resolved: answers({ ...CASHFLOW, account_ids: ["acc_1"], account_names: ["Betaalrekening"] }),
  },
  {
    label: "a block that reads no transactions",
    resolved: answers(null),
  },
  {
    label: "a block from before the stamp",
    resolved: answers(undefined),
  },
  {
    label: "a scope that restricts no accounts",
    resolved: answers(
      { ...CASHFLOW, restricts_accounts: false },
      { ...CASHFLOW, restricts_accounts: false },
    ),
  },
];

function canvas(resolved: ReportResolvedWidget[], cover: boolean) {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={resolved}
      period={PERIOD}
      cover={cover}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

function payloadOf(resolved: ReportResolvedWidget[]): RenderTemplatePayload {
  return {
    config: CONFIG,
    resolved_widgets: resolved,
    template_name: "Household report",
    template_description: "",
    from_date: PERIOD.fromDate,
    to_date: PERIOD.toDate,
    generated_at: "2026-09-01T10:00:00",
    locale: "en",
    fx_estimate_currencies: [],
  };
}

const accountsLines = (root: Element) => root.querySelectorAll("[data-paper-accounts]").length;

describe("the cover's silence, at every place the line is drawn", () => {
  it("names both accounts on the cover when the two blocks agree — the control", () => {
    const { container, unmount } = canvas(answers(CASHFLOW), true);
    const line = container.querySelector("[data-paper-cover] [data-paper-accounts]");
    expect(line?.textContent, "the cover carries both names").toContain(NAMES);
    expect(accountsLines(container), "and nowhere else").toBe(1);
    unmount();
  });

  it("names them in the page-1 head when there is no cover — the control", () => {
    const { container, unmount } = canvas(answers(CASHFLOW), false);
    const line = container.querySelector("[data-paper-page] [data-paper-accounts]");
    expect(line?.textContent, "the head carries both names").toContain(NAMES);
    expect(accountsLines(container), "and nowhere else").toBe(1);
    unmount();
  });

  it.each(REFUSALS)("the canvas cover says nothing for $label", ({ resolved }) => {
    const { container, unmount } = canvas(resolved, true);
    expect(container.querySelector("[data-paper-cover]"), "a cover is drawn").not.toBeNull();
    expect(accountsLines(container), "and it is silent").toBe(0);
    unmount();
  });

  it.each(REFUSALS)("the page-1 head says nothing for $label", ({ resolved }) => {
    const { container, unmount } = canvas(resolved, false);
    expect(container.querySelector("[data-paper-page]"), "a page is drawn").not.toBeNull();
    expect(accountsLines(container), "and its head is silent").toBe(0);
    unmount();
  });

  it("hands the finisher the line when the two blocks agree — the control", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payloadOf(answers(CASHFLOW))} />);
    expect(
      document.querySelector("#report-builder-print-target .report-cover-accounts")?.textContent,
    ).toBe(NAMES);
    view.unmount();
  });

  it.each(REFUSALS)("hands the finisher nothing for $label", ({ resolved }) => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payloadOf(resolved)} />);
    expect(
      document.getElementById("report-builder-print-target"),
      "the document rendered",
    ).not.toBeNull();
    expect(document.querySelector(".report-cover-accounts"), "and carries no line").toBeNull();
    view.unmount();
  });
});
