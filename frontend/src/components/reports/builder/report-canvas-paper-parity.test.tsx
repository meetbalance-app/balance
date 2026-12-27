/**
 * The number on the canvas and the number on the printed page are the same number.
 *
 * HELD BY NOTHING, which is how an invariant sweep of the report surface found it. It holds by
 * CONSTRUCTION: both surfaces mount the same `GeneratedWidgetVisualization`, so there is one
 * renderer and two readers of it. Construction is not a guarantee — it is an arrangement nobody
 * has written down, and `report-export-parity.test.tsx` (which sounds like it covers this)
 * compares only the SET of `data-widget-id` nodes each half draws. A set of ids says nothing
 * about the figures inside them.
 *
 * WHAT IT COSTS WHEN IT GOES. Give the print document its own renderer in a redesign — the
 * obvious move when the paper wants a different chart library, a different table, a different
 * anything — and the canvas and the PDF can print DIFFERENT FIGURES for the same block with every
 * test in this directory green. The reader signs off on screen and posts the other document.
 *
 * SO THIS ASSERTS THE MONEY, NOT THE MARKUP, and it does it across the two real components rather
 * than by mounting one symbol twice: `LayoutGridCanvas` (what the reader arranges) against
 * `ReportPrintDocument` (what leaves the house), on one resolved widget.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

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

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 5 }],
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
      style: { title: "Where it went" },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER = [
  {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "top_categories_by_spend",
    total_rows: 3,
    dataset: [
      { category: "Rent", expense: 1425.5 },
      { category: "Groceries", expense: 612.34 },
      { category: "Transport", expense: 88.05 },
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

/** Every amount in a subtree, as the reader reads it. */
function amounts(scope: ParentNode): string[] {
  return ((scope.textContent ?? "").match(/€\s?−?-?[\d.,]+/g) ?? []).map((s) =>
    s.replace(/\s+/g, " ").trim(),
  );
}

describe("two readers of one report", () => {
  it("prints the same amounts on the canvas as on the page", () => {
    const canvas = renderWithI18n(
      <LayoutGridCanvas
        config={CONFIG}
        resolvedWidgets={ANSWER}
        period={PERIOD}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    const onCanvas = amounts(document.body);
    canvas.unmount();

    const paper = renderWithI18n(
      <ReportPrintDocument
        config={CONFIG}
        resolvedWidgets={ANSWER}
        templateName="Where it went"
        templateDescription=""
        fromDate={PERIOD.fromDate}
        toDate={PERIOD.toDate}
        generatedAt="2026-01-31T12:00:00Z"
      />,
    );
    const onPaper = amounts(document.body);
    paper.unmount();

    /* THE INSTRUMENT. With no amounts on either side "they agree" is true and means nothing —
       which is how a parity assertion comes to read as more coverage than it has. */
    expect(onCanvas.length, "the canvas drew amounts to compare").toBeGreaterThan(0);
    expect(onPaper.length, "and so did the printed page").toBeGreaterThan(0);

    const missing = onCanvas.filter((value) => !onPaper.includes(value));
    expect(
      missing,
      `the canvas shows figures the printed page does not: ${missing.join(" · ")}`,
    ).toEqual([]);
  });

  it("and the check can fail — the same comparison over two sets built to differ", () => {
    /* THE INVERSION. Without this, an `amounts()` that returned [] for the paper would make the
       assertion above vacuous, and a filter that always returned [] would make it unfailable. */
    const onCanvas = ["€ 1.425,50", "€ 612,34"];
    const onPaper = ["€ 1.425,50", "€ 612,00"];
    expect(onCanvas.filter((v) => !onPaper.includes(v))).toEqual(["€ 612,34"]);
  });
});

describe("and the same SHAPE, not only the same figures", () => {
  /* THE HALF THIS FILE DID NOT COVER, found by looking at the running builder rather than by
     reading it. The parity above holds for a table, because a table is a table on both surfaces.
     A FLOW IS NOT: `GeneratedWidgetVisualization` takes a `surface` prop and draws her money-flow
     bar for `paper` and a ribbon between two legend columns for `screen` — and the canvas was
     passing neither, so it got the default, which is `screen`.

     What that meant on :3010: the canvas drew the ribbon while the PDF drew her bar with the
     own-accounts branch in the transfer tone. Two shapes for one block, on the one screen whose
     whole premise is `ANTWOORD-canvas-is-papier.md`, and under her §13's promise that "wat je op
     het canvas ziet, is wat er in het bestand komt".

     A SOURCE ASSERTION, and deliberately so: what is wrong here is which VALUE is passed, and a
     rendered flow looks like a flow either way at the size a test mounts it. */
  const CANVAS = readFileSync(join(__dirname, "layout-grid-canvas.tsx"), "utf8");

  it("asks the shared renderer for the sheet, not the screen", () => {
    expect(CANVAS).toContain('surface="paper"');
  });

  it("draws her money-flow bar on the canvas, not the ribbon", () => {
    const flowConfig = {
      layout: [{ widgetId: "f1", x: 0, y: 0, w: 12, h: 5 }],
      widgets: [
        {
          id: "f1",
          type: "sankey",
          datasource: {
            key: "money_flow",
            dimensions: ["source", "target"],
            metrics: ["amount"],
            filters: {},
          },
          style: { title: "Money flow" },
        },
      ],
    } as unknown as ReportTemplateConfig;

    const flowAnswer = [
      {
        widget_id: "f1",
        widget_type: "sankey",
        datasource_key: "money_flow",
        dataset: [
          { source: "Salary", target: "Income", amount: 4000 },
          { source: "Income", target: "Housing", amount: 1400 },
          { source: "Income", target: "Savings", amount: 900 },
        ],
      } as unknown as ReportResolvedWidget,
    ];

    const view = renderWithI18n(
      <LayoutGridCanvas
        config={flowConfig}
        resolvedWidgets={flowAnswer}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
        period={PERIOD}
      />,
    );
    // Her printed shape carries named columns; the screen ribbon carries neither.
    expect(document.querySelectorAll("[data-flow-column]").length).toBeGreaterThan(0);
    expect(document.querySelector(".report-chart-shell-sankey")).toBeNull();
    view.unmount();
  });
});
