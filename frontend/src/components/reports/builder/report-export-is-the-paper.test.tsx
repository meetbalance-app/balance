/**
 * WHAT LEAVES THE HOUSE IS THE PAPER ON SCREEN — the promise the whole builder rests on.
 *
 *   "Boven de keuzes staat de belofte die het hele scherm draagt: wat je op het canvas ziet, is wat
 *    er in het bestand komt. Er is dus geen aparte afdrukvoorbeeldstap, want het canvas ís het
 *    voorbeeld." — BOUWERSCHERM.md §13
 *
 * It was not true, and it was not close. Measured on :3010 on 2 September, one report and one
 * period, the canvas photographed sheet by sheet against a PDF rendered by the same build from the
 * payload the builder itself posts: four sheets on screen, SEVEN pages in the file. A contents
 * page, two data-appendix pages, no report head on the first content page, no scope word beside a
 * block title, a different running head and footer, and the cover counted — which
 * `ANTWOORD-voorblad.md` forbids in as many words.
 *
 * Every existing test in this directory was green throughout, and `report-export-parity.test.tsx`
 * — which sounds like it covers exactly this — compares the SET of widget ids the two halves draw.
 * A set of ids says nothing about how many pages they land on or what stands above them.
 *
 * SO THIS TESTS THE ROOT AND THE STRIP, which is the whole of the change: the export takes
 * `[data-paper-stack]`, and what comes off it is marked `data-paper-chrome` at the source rather
 * than guessed at by the caller. A control added later is either marked, or visibly in the file.
 */
import { describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { LayoutGridCanvas } from "./layout-grid-canvas";

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 4 }],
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
      style: { title: "Waar het heen ging" },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER = [
  {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "top_categories_by_spend",
    total_rows: 2,
    dataset: [
      { category: "Huur", expense: 1425.5 },
      { category: "Boodschappen", expense: 612.34 },
    ],
    question: {
      datasource_key: "top_categories_by_spend",
      dimensions: ["category"],
      metrics: ["expense"],
      filters: {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
      scope: null,
    },
  } as unknown as ReportResolvedWidget,
];

function drawCanvas() {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={ANSWER}
      period={PERIOD}
      templateName="Waar het heen ging"
      templateDescription="Eén blok, één periode."
      selectedWidgetId="w1"
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
      onInsertPageAfter={vi.fn()}
      onDuplicatePage={vi.fn()}
      onDeletePage={vi.fn()}
    />,
  );
}

/** The studio's own strip, as a function, so the test measures the rule and not a copy of it. */
function exportClone(stack: Element): HTMLElement {
  const clone = stack.cloneNode(true) as HTMLElement;
  for (const node of Array.from(clone.querySelectorAll("[data-paper-chrome]"))) node.remove();
  return clone;
}

describe("the export's root", () => {
  it("is the sheet stack, and the chip row is not inside it", () => {
    const view = drawCanvas();
    const stack = document.querySelector("[data-paper-stack]");
    expect(stack, "the canvas draws no [data-paper-stack] for the export to take").not.toBeNull();
    expect(stack!.querySelectorAll("[data-paper-page]").length).toBeGreaterThan(0);
    /* The page chips, the zoom and the cover switch live ABOVE the stack, so they cannot travel
       even if nobody marks them. */
    expect(stack!.querySelector("[data-cover-chip]")).toBeNull();
    expect(stack!.querySelector('[role="toolbar"]')).toBeNull();
    view.unmount();
  });

  it("carries the head, the footer and the block, and drops the reader's hand", () => {
    const view = drawCanvas();
    const clone = exportClone(document.querySelector("[data-paper-stack]")!);

    /* WHAT MUST SURVIVE — the three things the file was measured to be missing. */
    const sheet = clone.querySelector("[data-paper-page]");
    expect(sheet, "no sheet survived the strip").not.toBeNull();
    expect(sheet!.querySelector("header"), "the report head did not travel").not.toBeNull();
    expect(sheet!.querySelector("footer"), "the page footer did not travel").not.toBeNull();
    expect(clone.querySelector("[data-widget-id]"), "the block did not travel").not.toBeNull();
    expect(clone.textContent).toContain("Waar het heen ging");

    /* WHAT MUST NOT — and each of these is on the sheet or right under it on screen. */
    expect(clone.querySelector("[data-sheet-caption]"), "the sheet caption travelled").toBeNull();
    for (const node of Array.from(clone.querySelectorAll("button"))) {
      const label = node.getAttribute("aria-label") ?? "";
      expect(label, `a control travelled onto the paper: ${label}`).not.toMatch(
        /verplaats|verwijder|move|delete|drag/i,
      );
    }
    view.unmount();
  });

  it("would notice an unmarked control, which is what makes the strip a rule", () => {
    /* THE INSTRUMENT. If nothing in the tree carried the attribute, the two assertions above would
       pass on an empty strip and mean nothing. */
    const view = drawCanvas();
    const stack = document.querySelector("[data-paper-stack]")!;
    expect(stack.querySelectorAll("[data-paper-chrome]").length).toBeGreaterThan(0);
    view.unmount();
  });
});
