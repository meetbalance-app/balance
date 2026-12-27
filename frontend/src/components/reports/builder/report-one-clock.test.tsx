/**
 * RULE 57 — ONE CLOCK. The printed document dates its figures once, and the date is the moment
 * the server resolved them (`generated_at`), never the moment the PDF was rendered.
 *
 * Until #772 (2 September 2026) `buildCoverHtml` printed `Generated` off the renderer's
 * `new Date()` whenever the studio's localized stamp carried no `T` — which it never does —
 * while the appendix printed `Generated` off the payload. Two words, two clocks, never equal on
 * the on-demand path. Her cover ruling took the row off; this file keeps it off, and keeps every
 * other stamp on the payload's clock. The renderer's clock is faked five years out so any print of
 * `new Date()` — ISO, `formatDateTime`, the old `formatGeneratedAtLabel` — carries a year the
 * payload cannot.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";
import {
  buildCoverHtml,
  buildPrintCss,
  parseLabels,
  type ReportMeta,
} from "@/lib/report-pdf-finish";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { renderWithI18n } from "@/test/render";
import { LayoutGridCanvas } from "./layout-grid-canvas";

const RENDER_NOW = new Date("2031-06-07T08:09:10Z");
const RESOLVED_AT = "2026-02-15T10:00:00";
/* The on-demand shape: `formatDateTime(result.generated_at)` — localized, no `T`. */
const RESOLVED_AT_LOCALIZED = "15 Feb 2026, 10:00";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});
beforeEach(() => vi.useFakeTimers({ now: RENDER_NOW, toFake: ["Date"] }));
afterEach(() => vi.useRealTimers());

const CONFIG = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "kpi",
      datasource: { key: "cashflow_by_category", dimensions: ["category"], metrics: ["net"] },
      style: { title: "Block 1" },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER = [
  {
    widget_id: "w1",
    widget_type: "kpi",
    datasource_key: "cashflow_by_category",
    question: {
      datasource: "cashflow_by_category",
      from_date: "2026-01-01",
      to_date: "2026-01-31",
    },
    dataset: [{ category: "Groceries", net: -120 }],
  },
] as unknown as ReportResolvedWidget[];

const PAYLOAD: RenderTemplatePayload = {
  config: CONFIG,
  resolved_widgets: ANSWER,
  template_name: "Household report",
  template_description: "",
  from_date: "2026-01-01",
  to_date: "2026-01-31",
  generated_at: RESOLVED_AT,
  locale: "en",
  fx_estimate_currencies: [],
  filtered: false,
  excluded_names: [],
};

const META: ReportMeta = {
  template: "Household report",
  generatedAt: RESOLVED_AT_LOCALIZED,
  title: "Household report",
  subtitle: "",
  period: "1 – 31 January 2026",
  domain: "balance.local",
  fxEstimate: "",
  cover: "",
  paper: "a4",
  widgets: [{ title: "Block 1" }],
  labels: {},
};

const occurrences = (text: string, needle: string): number => text.split(needle).length - 1;

describe("rule 57 — one clock on the printed document", () => {
  it("the mailed route prints the payload's clock once, in the appendix, and the renderer's never", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={PAYLOAD} />);
    const root = document.getElementById("report-builder-print-target");
    if (!root) throw new Error("no export root was rendered — nothing was measured");
    /* The document's own word for it, read off the attribute the finisher scrapes — the gate
       must survive the owner rewording the label. */
    const label = root.getAttribute("data-pdf-label-generated") ?? "";
    expect(label, "the instrument: the label the finisher scrapes").not.toBe("");
    const stamps = Array.from(root.querySelectorAll("p"))
      .map((p) => (p.textContent ?? "").trim())
      .filter((text) => text.startsWith(`${label}:`));
    /* D7 (13 September): the mailed route hands the appendix a DATE, `formatDateTime(generated_at)`,
       not the ISO string — so the stamp is the payload's moment in the reader's spelling. */
    expect(stamps, "one stamp, and it is the payload's").toEqual([
      `${label}: ${formatDateTime(RESOLVED_AT)}`,
    ]);
    expect(root.textContent, "the renderer's clock reaches no page").not.toContain("2031");
    view.unmount();
  });

  it("the finisher's own cover and running chrome carry no clock at all", () => {
    const labels = parseLabels({});
    const cover = buildCoverHtml(META);
    const css = buildPrintCss(META, labels);
    expect(cover, "the instrument: a cover was built").toContain(META.period);
    for (const [name, html] of [
      ["cover", cover],
      ["print css", css],
    ] as const) {
      expect(html, `${name} prints the label`).not.toContain(labels.generated);
      expect(html, `${name} prints the resolve stamp`).not.toContain(META.generatedAt);
      expect(html, `${name} prints the renderer's clock`).not.toContain("2031");
    }
  });

  it("the canvas paper — the on-demand payload — dates itself once, in the head of page 1", () => {
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={CONFIG}
        resolvedWidgets={ANSWER}
        period={{ fromDate: "2026-01-01", toDate: "2026-01-31" }}
        templateName="Household report"
        generatedAt={RESOLVED_AT_LOCALIZED}
        cover
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    const stack = document.querySelector<HTMLElement>("[data-paper-stack]");
    if (!stack) throw new Error("no paper stack was rendered — nothing was measured");
    expect(
      stack.querySelectorAll("[data-paper-cover]").length,
      "the instrument: the cover sheet is on the stack",
    ).toBe(1);
    expect(
      stack.querySelectorAll("[data-paper-appendix]").length,
      "the instrument: an appendix sheet was drawn and measured",
    ).toBeGreaterThan(0);
    const text = stack.textContent ?? "";
    expect(occurrences(text, RESOLVED_AT_LOCALIZED), "one stamp on the whole stack").toBe(1);
    expect(text, "the renderer's clock reaches no sheet").not.toContain("2031");
    view.unmount();
  });
});

describe("the mailed route dates its figures in the reader's clock (#1800)", () => {
  /* The headless browser runs in the server's zone, and it read the dispatcher's naive UTC moment
     as its own local time: a report made at 23:30 UTC on a winter day said "15 Jan, 23:30" where
     the reader in Amsterdam was at 00:30 on the 16th. The payload names the zone now. */
  it.each([
    ["with its offset, as the dispatcher sends it", "2026-01-16T00:30:00+01:00"],
    ["as naive UTC, the convention of every server stamp", "2026-01-15T23:30:00"],
  ])(
    "a report made at 23:30 UTC on a winter day carries the Amsterdam date and hour, %s",
    (_, at) => {
      const view = renderWithI18n(
        <ReportTemplatePrint
          payload={{ ...PAYLOAD, generated_at: at, time_zone: "Europe/Amsterdam" }}
        />,
      );
      const root = document.getElementById("report-builder-print-target");
      if (!root) throw new Error("no export root was rendered — nothing was measured");
      const stamp = root.getAttribute("data-report-generated-at") ?? "";

      expect(stamp).toContain("16 Jan 2026");
      expect(stamp).toContain("00:30");
      view.unmount();
    },
  );
});
