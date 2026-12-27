/**
 * A SCHEDULED report prints its money in the installation's base currency (#1928).
 *
 * The headless page that prints a scheduled report has no session and no mirror: the region it
 * writes in comes with the render payload. The payload carried the country and the zone and not
 * the base, so the page kept the euro a fresh browser starts with, and a dollar installation's
 * mailed PDF printed "€" in every money cell. The backend now sends `base_currency`
 * (`test_report_pdf_payload_base_currency.py`) and the page adopts it with the country. How the
 * document writes a base it was given is `report-print-base-currency.test.tsx`.
 */
import { afterEach, beforeAll, describe, expect, it } from "vitest";

import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { renderWithI18n } from "@/test/render";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});
afterEach(() => setInstallationRegion(DEFAULT_REGION));

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "Spending" },
    },
  ],
};

const ANSWER = [
  {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "top_categories_by_spend",
    dataset: [
      { category: "Rent", expense: 1234.5 },
      { category: "Food", expense: 1200 },
    ],
  },
] as unknown as ReportResolvedWidget[];

function payloadIn(country: string, base?: string): RenderTemplatePayload {
  return {
    config: CONFIG,
    resolved_widgets: ANSWER,
    template_name: "Spending",
    template_description: "",
    from_date: "2026-01-01",
    to_date: "2026-01-31",
    generated_at: "2026-02-15T10:00:00+01:00",
    time_zone: "Europe/Amsterdam",
    country,
    country_chosen: true,
    ...(base ? { base_currency: base } : {}),
    locale: "en",
    fx_estimate_currencies: [],
    filtered: false,
    excluded_names: [],
  };
}

/** The widget's own amount cells, and the whole printed document. */
function printed(): { cells: string[]; text: string } {
  const root = document.getElementById("report-builder-print-target");
  // An absent document would make every assertion below vacuous.
  if (!root) throw new Error("no export root was rendered — nothing was measured");
  const table = root.querySelector("table");
  const cells = Array.from(table?.querySelectorAll('td[data-numeric="true"]') ?? []).map((td) =>
    (td.textContent ?? "").trim(),
  );
  expect(cells, "the instrument: both rows printed an amount").toHaveLength(2);
  return { cells, text: root.textContent ?? "" };
}

describe("a scheduled report writes its money in the payload's base currency", () => {
  it("prints dollars, and no euro anywhere, on a dollar installation", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payloadIn("US", "USD")} />);
    const { cells, text } = printed();
    expect(cells).toEqual(["$1,234.50", "$1,200.00"]);
    expect(text).toContain("$");
    expect(text).not.toContain("€");
    view.unmount();
  });

  it("prints whole yen on a yen installation", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payloadIn("JP", "JPY")} />);
    const { cells, text } = printed();
    for (const cell of cells) expect(cell).toMatch(/[¥￥]/);
    // The yen has no minor unit: 1,234.5 is written as a whole number, never with two decimals.
    expect(cells[0]).toMatch(/1[.,\s]?23[45]$/);
    expect(cells[1]).toMatch(/1[.,\s]?200$/);
    expect(text).not.toContain("€");
    view.unmount();
  });

  it("keeps the euro for a payload stashed by a backend that did not send the base", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payloadIn("NL")} />);
    for (const cell of printed().cells) expect(cell).toContain("€");
    view.unmount();
  });
});
