/**
 * A foreign amount with no rate, withheld from the figures, must not leave the building without a
 * record of it.
 *
 * THE DEFECT. The planner has computed `fx_estimate_currencies` since the disclosure was built,
 * and no artefact has ever carried it. It died three times over: the response schema had no field
 * for it, the headless render payload copied only the widgets, and `ReportPrintDocument` declared
 * an `fxEstimateCurrencies` prop that no caller passed. The health check, the data attribute, the
 * localized label and the `@page` footer slot all existed and were all fed nothing.
 *
 * BOTH PDF PATHS ARE ASSERTED IN ONE TEST ON PURPOSE. They are separate hops with separate
 * plumbing — the subscription PDF goes through a render session, the download goes through a DOM
 * scrape — so a repair of one leaves the other silent, and one test that covers both is the only
 * shape that cannot go half-green.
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

const HELD_WITHOUT_A_RATE = ["CHF", "JPY"];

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
  fx_estimate_currencies: HELD_WITHOUT_A_RATE,
};

/** Answer every widget the studio asks about, with the same caveat on the response. */
function resolveEveryWidgetWithFxEstimate() {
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
        fx_estimate_currencies: HELD_WITHOUT_A_RATE,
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

describe("the FX-estimate caveat reaches the artefact", () => {
  it("is stamped on the export root of both PDF paths", async () => {
    // PATH 1 — the headless template PDF, which every subscription delivery goes through.
    const headless = renderWithI18n(<ReportTemplatePrint payload={HEADLESS_PAYLOAD} />);
    expect(
      exportRoot().getAttribute("data-report-fx-estimate"),
      "the headless render page must carry the currencies the backend computed",
    ).toBe("CHF,JPY");
    headless.unmount();

    // PATH 2 — the on-demand builder export, i.e. what the DOM scrape picks up for both the
    // download and the share-by-email.
    /* IT IS READ OFF THE PAPER NOW, NOT OFF AN EXPORT ROOT'S ATTRIBUTE. The scrape takes the
       canvas (`data-paper-stack`), and the caveat stands where her §1 puts it: one footnote, on
       the last sheet, above the footer. The old off-screen document that carried it as an
       attribute left the builder on 3 September. Same claim, same path, the subject it actually
       has. */
    resolveEveryWidgetWithFxEstimate();
    const studio = renderWithI18n(<ReportBuilderStudio />);
    await click(document.querySelector("article button.w-full.text-left"), "the first preset");
    /* NO BUTTON TO PRESS ANY MORE. The manual re-resolve went on the designer's ruling of
     28 August, and the loop asks for the config whenever the canvas carries a different one —
     including the moment a preset is picked. So the wait replaces the click. */
    await settle();
    const note = document.querySelector("[data-paper-fx-note]");
    if (!note) throw new Error("no FX footnote was drawn on the paper — nothing was measured");
    expect(
      note.getAttribute("data-paper-fx-note"),
      "the paper the PDF is scraped from must carry it, or the downloaded PDF states nothing",
    ).toBe("CHF,JPY");
    expect(
      document.querySelectorAll("[data-paper-fx-note]").length,
      "one footnote, on the last sheet — her section 1",
    ).toBe(1);
    studio.unmount();
  });

  it("stamps nothing when every currency had a rate", () => {
    // The other half. A repair that hard-codes a caveat onto every report fails here.
    const view = renderWithI18n(
      <ReportTemplatePrint payload={{ ...HEADLESS_PAYLOAD, fx_estimate_currencies: [] }} />,
    );
    expect(exportRoot().getAttribute("data-report-fx-estimate")).toBe("");
    view.unmount();
  });
});
