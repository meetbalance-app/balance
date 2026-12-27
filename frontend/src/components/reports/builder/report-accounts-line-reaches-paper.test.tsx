/**
 * Rule 63: the accounts line on the paper is the WHOLE report's answer, on both surfaces.
 * `coveredAccounts` names the accounts only when every block was counted over one scope, and
 * that answer — not the first block's scope — is what the canvas cover or page-1 head draws and
 * what the mailed route hands its finisher. A call site reading the first block instead keeps
 * every pure-function test green and prints a claim on the cover that half the figures deny.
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
const SPEND: ReportWidgetScope = {
  ...CASHFLOW,
  name: "spend",
  account_ids: ["acc_1"],
  account_names: ["Betaalrekening"],
};
const UNRESTRICTED: ReportWidgetScope = { ...CASHFLOW, restricts_accounts: false };

type Scope = ReportWidgetScope | null | undefined;

/** Every pair whose FIRST block alone would fill the line, and whose whole says nothing. */
const SILENT: ReadonlyArray<readonly [string, readonly [Scope, Scope]]> = [
  ["the two blocks were counted under different scopes", [CASHFLOW, SPEND]],
  ["one block reads no transactions at all (a null scope)", [CASHFLOW, null]],
  ["one block predates the stamp (no question)", [CASHFLOW, undefined]],
  ["the shared scope restricts no accounts", [UNRESTRICTED, UNRESTRICTED]],
];

/** Two blocks, one per sheet: the canvas draws two pages and, on request, a cover before them. */
function configOf(type: "kpi" | "table"): ReportTemplateConfig {
  return {
    pages: [["w1"], ["w2"]],
    layout: [
      { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
      { widgetId: "w2", x: 0, y: 4, w: 12, h: 4 },
    ],
    widgets: ["w1", "w2"].map((id) => ({
      id,
      type,
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["net"],
        filters: {},
      },
      style: { title: `Block ${id}` },
    })),
  };
}

/**
 * ONE SCOPE PER BLOCK. The neighbouring fixtures stamp the same scope on every block, and that
 * is exactly the shape that cannot tell the rule from "read the first block's scope".
 */
function answersUnder(
  config: ReportTemplateConfig,
  scopes: readonly [Scope, Scope],
): ReportResolvedWidget[] {
  return config.widgets.map((widget, i) => {
    const scope = scopes[i];
    return {
      widget_id: widget.id,
      widget_type: widget.type,
      datasource_key: "cashflow_by_category",
      dataset: [{ category: "Groceries", income: 0, expense: 120, net: -120 }],
      question:
        scope === undefined
          ? undefined
          : {
              datasource_key: "cashflow_by_category",
              dimensions: ["category"],
              metrics: ["net"],
              filters: {},
              from_date: PERIOD.fromDate,
              to_date: PERIOD.toDate,
              scope,
            },
    };
  });
}

function canvasUnder(scopes: readonly [Scope, Scope], cover: boolean) {
  const config = configOf("kpi");
  return renderWithI18n(
    <LayoutGridCanvas
      config={config}
      resolvedWidgets={answersUnder(config, scopes)}
      period={PERIOD}
      cover={cover}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

function payloadUnder(scopes: readonly [Scope, Scope]): RenderTemplatePayload {
  const config = configOf("table");
  return {
    config,
    resolved_widgets: answersUnder(config, scopes),
    template_name: "Household report",
    template_description: "A complete household story",
    from_date: PERIOD.fromDate,
    to_date: PERIOD.toDate,
    generated_at: "2026-09-01T10:00:00",
    locale: "en",
    fx_estimate_currencies: [],
  };
}

function exportRoot(): HTMLElement {
  const root = document.getElementById("report-builder-print-target");
  if (!root) throw new Error("no export root was rendered — nothing was measured");
  return root;
}

describe("the accounts line on the canvas is the whole report's answer", () => {
  it("names every account on the cover when the blocks agree", () => {
    const { container, unmount } = canvasUnder([CASHFLOW, CASHFLOW], true);
    expect(container.querySelectorAll("[data-paper-page]").length, "both sheets drawn").toBe(2);
    expect(
      container.querySelector("[data-paper-cover] [data-paper-accounts]")?.textContent,
      "the names themselves, not merely a line",
    ).toContain("Betaalrekening · Spaarrekening");
    unmount();
  });

  it("names every account in the page-1 head when there is no cover", () => {
    const { container, unmount } = canvasUnder([CASHFLOW, CASHFLOW], false);
    expect(container.querySelector("[data-paper-cover]"), "no cover was drawn").toBeNull();
    expect(
      container.querySelector("[data-paper-page] [data-paper-accounts]")?.textContent,
      "the names themselves, not merely a line",
    ).toContain("Betaalrekening · Spaarrekening");
    unmount();
  });

  for (const [why, scopes] of SILENT) {
    it(`draws no accounts line anywhere when ${why} — with a cover and without`, () => {
      /* Both compositions, because the line stands on the cover when there is one and in the
         page-1 head when there is not: a refusal that reaches one and not the other is a report
         that lies on half its exports. */
      for (const cover of [true, false]) {
        const { container, unmount } = canvasUnder(scopes, cover);
        expect(
          container.querySelectorAll("[data-paper-page]").length,
          `cover ${String(cover)}: both sheets were drawn at all`,
        ).toBe(2);
        expect(
          container.querySelector("[data-paper-cover]") !== null,
          `cover ${String(cover)}: the cover follows the switch`,
        ).toBe(cover);
        expect(
          container.querySelectorAll("[data-paper-accounts]").length,
          `cover ${String(cover)}: silence, not the first block's accounts`,
        ).toBe(0);
        unmount();
      }
    });
  }
});

describe("the accounts line the mailed route hands its finisher is the report's answer", () => {
  it("names every account when the blocks agree", () => {
    const view = renderWithI18n(
      <ReportTemplatePrint payload={payloadUnder([CASHFLOW, CASHFLOW])} />,
    );
    const root = exportRoot();
    expect(root.querySelectorAll(".report-print-widget").length, "both blocks drawn").toBe(2);
    const line = root.querySelector(".report-cover-accounts");
    expect(line?.textContent, "the names themselves").toBe("Betaalrekening · Spaarrekening");
    expect(line?.getAttribute("data-label")).toBe("Accounts in this report");
    view.unmount();
  });

  for (const [why, scopes] of SILENT) {
    it(`hands the finisher no line when ${why}`, () => {
      const view = renderWithI18n(<ReportTemplatePrint payload={payloadUnder(scopes)} />);
      const root = exportRoot();
      expect(root.querySelectorAll(".report-print-widget").length, "both blocks drawn").toBe(2);
      expect(
        root.querySelector(".report-cover-accounts"),
        "no line for the finisher to print — the first block's accounts are not the report's",
      ).toBeNull();
      view.unmount();
    });
  }
});
