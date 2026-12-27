/**
 * A rate that is out of date travels with the figures it converted (#2008).
 *
 * `fx.stale_currencies` reached the dashboard's panels and no report: the PDF said nothing about a
 * rate ten days old. The planner now names those currencies beside the ones without a rate, and
 * both PDF paths carry them: the canvas the download is scraped from prints them under the rate
 * footnote, and the headless page the scheduled send renders hands them to the finisher, whose
 * running footer names them. One test for both paths, as the missing-rate caveat has.
 */
import { act } from "react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateConfig } from "@/lib/types";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => ({})),
    reset: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  const mocked = Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)]));
  return mocked;
});

import * as useApi from "@/hooks/use-api";

import { ReportBuilderStudio } from "./report-builder-studio";
import {
  buildPrintCss,
  parseLabels,
  readReportMeta,
  type ReportMeta,
} from "@/lib/report-pdf-finish";
import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/accounts": NO_ANSWER,
    "/api/v1/categories": NO_ANSWER,
    "/api/v1/region": NO_ANSWER,
  }),
);

const HELD_WITH_AN_OLD_RATE = ["GBP"];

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
};

/** The render-session payload the backend stashes for the headless browser. */
const HEADLESS_PAYLOAD: RenderTemplatePayload = {
  config: CONFIG,
  resolved_widgets: [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "cashflow_by_category",
      dataset: [{ category: "Groceries", income: 0, expense: 120, net: -120 }],
    },
  ],
  template_name: "Household report",
  template_description: "A complete household story",
  from_date: "2026-01-01",
  to_date: "2026-01-31",
  generated_at: "2026-02-15T10:00:00",
  locale: "en",
  fx_estimate_currencies: [],
  fx_stale_currencies: HELD_WITH_AN_OLD_RATE,
};

/** Answer every widget the studio asks about, with the same caveat on the response. */
function resolveEveryWidgetWithAnOldRate() {
  vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync: vi.fn(
      async (payload: {
        config_json: { widgets: { id: string; type: string; datasource: { key: string } }[] };
      }) => ({
        template_id: "t1",
        generated_at: "2026-08-27T12:00:00Z",
        warnings: [],
        fx_estimate_currencies: [],
        fx_stale_currencies: HELD_WITH_AN_OLD_RATE,
        resolved_widgets: payload.config_json.widgets.map((w) => ({
          widget_id: w.id,
          widget_type: w.type,
          datasource_key: w.datasource.key,
          dataset: [{ month: "2026-01", income: 100, expenses: 60, net: 40 }],
        })),
      }),
    ),
  } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);
}

/** One more tick, so an effect that fires on a changed config has landed before we look. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function click(el: Element | null | undefined, what: string) {
  if (!el) throw new Error(`no control to click: ${what}`);
  await act(async () => {
    (el as HTMLElement).click();
    await Promise.resolve();
  });
}

function exportRoot(): HTMLElement {
  const root = document.getElementById("report-builder-print-target");
  // ASSERT WE ARRIVED. An absent node would make the reads below unreachable rather than wrong,
  // and a test that measures nothing is green for the same reason a correct one is.
  if (!root) throw new Error("no export root was rendered — nothing was measured");
  expect(
    root.getAttribute("data-report-template"),
    "a real report must be on the page",
  ).toBeTruthy();
  return root;
}

describe("an out-of-date rate reaches the artefact", () => {
  it("is named on both PDF paths", async () => {
    // PATH 1 — the headless page every scheduled send renders: a hidden line the finisher reads.
    const headless = renderWithI18n(<ReportTemplatePrint payload={HEADLESS_PAYLOAD} />);
    exportRoot();
    const meta = readReportMeta();
    if (!meta) throw new Error("the finisher read no meta — nothing was measured");
    expect(meta.fxStale, "the currencies the backend found out of date").toBe("GBP");
    expect(meta.fxStaleLabel).toBe("Exchange rate out of date");
    expect(
      buildPrintCss(meta, parseLabels({})),
      "the running footer of every page names them",
    ).toContain("Exchange rate out of date: GBP");
    headless.unmount();

    // PATH 2 — the canvas the download and the share-by-email are scraped from.
    resolveEveryWidgetWithAnOldRate();
    const studio = renderWithI18n(<ReportBuilderStudio />);
    await click(document.querySelector("article button.w-full.text-left"), "the first preset");
    await settle();
    const note = document.querySelector("[data-paper-fx-stale]");
    if (!note) throw new Error("no stale-rate line was drawn on the paper — nothing was measured");
    expect(note.getAttribute("data-paper-fx-stale")).toBe("GBP");
    expect(note.textContent).toBe("GBP · Exchange rate out of date");
    expect(
      document.querySelectorAll("[data-paper-fx-stale]").length,
      "once, on the last sheet",
    ).toBe(1);
    expect(document.querySelector("[data-paper-fx-note]"), "no rate is missing").toBeNull();
    studio.unmount();
  });

  it("names nothing when every rate is current", () => {
    const view = renderWithI18n(
      <ReportTemplatePrint payload={{ ...HEADLESS_PAYLOAD, fx_stale_currencies: [] }} />,
    );
    exportRoot();
    const meta = readReportMeta() as ReportMeta;
    expect(meta.fxStale).toBe("");
    expect(buildPrintCss(meta, parseLabels({}))).not.toContain("Exchange rate out of date");
    view.unmount();
  });
});
