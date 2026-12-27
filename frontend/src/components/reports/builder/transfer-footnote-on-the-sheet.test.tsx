/**
 * HER §26.1 ON THE SHEET — "In Overzicht staat een overboeking tussen eigen rekeningen er
 * helemaal niet, met een voetnoot op het vel die dat zegt."
 *
 * The mailed route (`ReportPrintDocument`) has printed the line under a statement since the
 * sentence was written; the canvas — the export and the file since 2 September — printed nothing,
 * so a reader of the PDF saw a total that does not match what left the account and no line saying
 * why. Both surfaces are rendered here on one statement, and each has to carry the line EXACTLY
 * ONCE: zero is the gap this closes, two would be one route inheriting the other's line.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { LayoutGridCanvas } from "./layout-grid-canvas";
import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

function config(filters: Record<string, unknown>): ReportTemplateConfig {
  return {
    layout: [{ widgetId: "s1", x: 0, y: 0, w: 12, h: 5 }],
    widgets: [
      {
        id: "s1",
        type: "statement",
        datasource: { key: "profit_loss", dimensions: ["line"], metrics: ["amount"], filters },
        style: { title: "Profit & loss" },
      },
    ],
  } as unknown as ReportTemplateConfig;
}

function answer(filters: Record<string, unknown>): ReportResolvedWidget[] {
  return [
    {
      widget_id: "s1",
      widget_type: "statement",
      datasource_key: "profit_loss",
      total_rows: 3,
      dataset: [
        { group: "income", kind: "line", label: "Salary", amount: 3000, signed: false },
        { group: "expense", kind: "line", label: "Rent", amount: 1425.5, signed: false },
        { group: "result", kind: "total", label: "Result", amount: 1574.5, signed: true },
      ],
      question: {
        datasource_key: "profit_loss",
        dimensions: ["line"],
        metrics: ["amount"],
        filters,
        from_date: PERIOD.fromDate,
        to_date: PERIOD.toDate,
        scope: null,
      },
    } as unknown as ReportResolvedWidget,
  ];
}

/** The §26.1 lines under the statement on the sheet, and the text of the first. */
function onTheCanvas(filters: Record<string, unknown>): { lines: number; text: string } {
  const view = renderWithI18n(
    <LayoutGridCanvas
      config={config(filters)}
      resolvedWidgets={answer(filters)}
      period={PERIOD}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
  const card = document.querySelector("[data-paper-page] [data-widget-id='s1']");
  if (!card) throw new Error("the statement was not drawn on the sheet — nothing was measured");
  const notes = card.querySelectorAll("[data-transfer-note]");
  const result = { lines: notes.length, text: notes[0]?.textContent?.trim() ?? "" };
  view.unmount();
  return result;
}

/** The same, on the mailed page. */
function onThePage(filters: Record<string, unknown>): { lines: number; text: string } {
  const view = renderWithI18n(
    <ReportPrintDocument
      config={config(filters)}
      resolvedWidgets={answer(filters)}
      templateName="Profit & loss"
      templateDescription=""
      fromDate={PERIOD.fromDate}
      toDate={PERIOD.toDate}
      generatedAt="2026-01-31T12:00:00Z"
    />,
  );
  const block = document.querySelector("[data-widget-id='s1']");
  if (!block) throw new Error("the statement was not printed — nothing was measured");
  const notes = block.querySelectorAll("[data-transfer-note]");
  const result = { lines: notes.length, text: notes[0]?.textContent?.trim() ?? "" };
  view.unmount();
  return result;
}

describe("her §26.1 under a statement, on both surfaces", () => {
  it("stands once under the statement on the sheet, as it does on the mailed page", () => {
    const canvas = onTheCanvas({});
    const page = onThePage({});
    expect(canvas.lines, "the canvas").toBe(1);
    expect(page.lines, "the mailed page").toBe(1);
    // One key, one sentence: the sheet says what the page says, in the reader's language.
    expect(canvas.text).not.toBe("");
    expect(canvas.text).toBe(page.text);
  });

  it("stands nowhere when the statement counts its own transfers", () => {
    expect(onTheCanvas({ exclude_internal: false }).lines).toBe(0);
    expect(onThePage({ exclude_internal: false }).lines).toBe(0);
  });
});
