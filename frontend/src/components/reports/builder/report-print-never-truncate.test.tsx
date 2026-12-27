/**
 * TOETS G11 — "op papier wordt nooit afgekapt; cellen lopen door op een tweede regel" (her §26.5).
 *
 * A name in a table's first column stands nowhere else on the sheet, so an ellipsis there is a
 * promise the page cannot keep: the reader has no hover and no wider window. jsdom lays nothing
 * out, so this measures the CONTRACT rather than the pixels — the full text is in the cell, the
 * name cell carries none of the four classes that clip or refuse to wrap, and no stylesheet the
 * paper is printed with sets `text-overflow`. Held for the table block and the paper ledger
 * (`paper-ledger.tsx`, `break-words` on the label) — the two places a long name lands.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { buildPrintCss, parseLabels, type ReportMeta } from "@/lib/report-pdf-finish";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { renderWithI18n } from "@/test/render";
import { PaperLedger } from "./paper-ledger";
import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

/** Forty-five characters, her own test case ("tegenpartijnaam van 45 tekens"). */
const LONG_NAME = "Vereniging van Eigenaren Keizersgracht 12-125";

const CONFIG = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: { key: "top_merchants", dimensions: ["merchant"], metrics: ["expense"] },
      style: { title: "Where the money went" },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER = [
  {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "top_merchants",
    question: {
      datasource_key: "top_merchants",
      dimensions: ["merchant"],
      metrics: ["expense"],
      filters: {},
      from_date: "2026-01-01",
      to_date: "2026-01-31",
    },
    dataset: [
      { merchant: LONG_NAME, expense: 1425.5 },
      { merchant: "Shell", expense: 45 },
    ],
  },
] as unknown as ReportResolvedWidget[];

/** The four ways a cell stops a name from reaching its second line. */
const CLIPS = /\b(?:truncate|text-ellipsis|overflow-hidden|whitespace-nowrap)\b/;

const META: ReportMeta = {
  template: "Household report",
  generatedAt: "15 Feb 2026, 10:00",
  title: "Household report",
  subtitle: "",
  period: "1 – 31 January 2026",
  domain: "balance.local",
  fxEstimate: "",
  cover: "",
  paper: "a4",
  widgets: [{ title: "Where the money went" }],
  labels: {},
};

describe("TOETS G11 — nothing on paper is cut short", () => {
  it("prints a 45-character name whole, in a cell that may wrap and may not clip", () => {
    expect(LONG_NAME, "the instrument: her length").toHaveLength(45);
    const view = renderWithI18n(
      <ReportPrintDocument
        config={CONFIG}
        resolvedWidgets={ANSWER}
        templateName="Household report"
        templateDescription=""
        fromDate="2026-01-01"
        toDate="2026-01-31"
        generatedAt="2026-02-15T10:00:00"
      />,
    );
    const cells = Array.from(
      document.querySelectorAll<HTMLElement>(
        '[data-widget-id="w1"] tbody td[data-numeric="false"]',
      ),
    );
    const cell = cells.find((td) => (td.textContent ?? "").trim() === LONG_NAME);
    if (!cell)
      throw new Error(
        `the name is not on the sheet whole: ${cells.map((c) => c.textContent).join(" | ")}`,
      );
    expect(cell.className, "the name cell neither clips nor refuses to wrap").not.toMatch(CLIPS);
    for (
      let el = cell.parentElement;
      el && !el.hasAttribute("data-widget-id");
      el = el.parentElement
    ) {
      expect(el.className, `an ancestor (${el.tagName}) clips the row`).not.toMatch(
        /\btruncate\b|\btext-ellipsis\b/,
      );
    }
    view.unmount();
  });

  it("gives the ledger's label room to wrap and its figure the one line it needs", () => {
    const view = renderWithI18n(
      <PaperLedger
        rows={[{ key: "r1", label: LONG_NAME, value: "€ 1.425,50" }]}
        total={{ label: "Total", value: "€ 1.425,50" }}
      />,
    );
    const label = Array.from(document.querySelectorAll<HTMLElement>("span")).find(
      (el) => (el.textContent ?? "").trim() === LONG_NAME,
    );
    if (!label) throw new Error("the ledger did not print the name whole");
    const row = label.closest("[data-ledger-row]") ?? label.parentElement?.parentElement;
    const chain = [label, label.parentElement, row].filter(Boolean) as HTMLElement[];
    expect(
      chain.some((el) => /\bbreak-words\b/.test(el.className)),
      "the label column declares that it wraps",
    ).toBe(true);
    for (const el of chain) expect(el.className, "the label column never clips").not.toMatch(CLIPS);
    view.unmount();
  });

  it("prints no ellipsis rule in the stylesheet the PDF is finished with", () => {
    const css = buildPrintCss(META, parseLabels({}));
    expect(css.length, "the instrument: a stylesheet was built").toBeGreaterThan(1000);
    expect(css, "text-overflow on paper is a cut").not.toMatch(/text-overflow\s*:/);
  });
});
