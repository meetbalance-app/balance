/**
 * The two controls of a block: there when the block is chosen, and top-left on the block.
 *
 * THE PLACE CHANGED ON 19 SEPTEMBER 2026 (her stuk 2.1, option b): top-left, on every block, on
 * every window. The history below is why the rule before it — two placements read from her
 * drawing — was measured and replaced: at 1320px the inspector stood over the top-right corner
 * that rule chose, so the grip was covered on the block a reader had just selected.
 *
 * MEASURED ON :3010 on 2 September, all six blocks of the household report, each selected with a
 * click and the pointer then moved off the sheet — which is the gesture the owner described:
 *
 *     w1  selected  opacity 0  controls 1289..1314    (the margin)
 *     w2  selected  opacity 0  controls  961..986     over w3's title "Uitgaven per categorie"
 *     w5  selected  opacity 0  controls  961..986     over w6's title "Betaalvolumekaart"
 *
 * His words: "klik een blok aan en de bediening rechts is nauwelijks zichtbaar en ligt óver de
 * titel. Dat is in elk rapport zo." Both halves are here.
 *
 * WHY A TEST AND NOT A LOOK. Neither half is visible in a screenshot: the controls are painted at
 * zero opacity, so a photograph of a selected block shows an empty margin either way, and the
 * position only goes wrong on a HALF-WIDTH block in the left column — two of the six on this
 * report, none at all on a report of full-width blocks.
 *
 * AND THEN THE REPAIR WAS WRONG TOO. Sending every block's controls to the margin cured the
 * overlap and created the owner's complaint: a left block's buttons at the far right of the
 * sheet, past the block they do not belong to. Her drawing had the answer all along and neither
 * repair had read it — she uses TWO placements, chosen by whether anything sits to the block's
 * right. Measured 2 September 2026, seven control clusters in `bouwerscherm vorm.dc.html`.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { LayoutGridCanvas } from "./layout-grid-canvas";

beforeAll(() => {
  /* recharts asks for one on mount; jsdom has none. The same three lines as every other test in
     this directory that renders a chart. */
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

/** Two half-width blocks side by side — the arrangement the controls landed in the middle of. */
const CONFIG: ReportTemplateConfig = {
  layout: [
    { widgetId: "left", x: 0, y: 0, w: 6, h: 3 },
    { widgetId: "right", x: 6, y: 0, w: 6, h: 3 },
  ],
  widgets: [
    {
      id: "left",
      type: "pie",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "Links" },
    },
    {
      id: "right",
      type: "pie",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "Rechts" },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER: ReportResolvedWidget[] = ["left", "right"].map(
  (id) =>
    ({
      widget_id: id,
      widget_type: "pie",
      datasource_key: "top_categories_by_spend",
      total_rows: 1,
      dataset: [{ category: "Huur", expense: 1425.5 }],
      question: {
        datasource_key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
        from_date: PERIOD.fromDate,
        to_date: PERIOD.toDate,
        scope: null,
      },
    }) as unknown as ReportResolvedWidget,
);

function draw(selectedWidgetId: string | null) {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={ANSWER}
      period={PERIOD}
      selectedWidgetId={selectedWidgetId}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

const controlsOf = (id: string) =>
  document.querySelector(`[data-widget-id="${id}"] [data-paper-chrome]`) as HTMLElement | null;

describe("the controls beside a block", () => {
  it("are painted when the block is chosen, not only under a pointer", () => {
    const view = draw("left");
    const controls = controlsOf("left");
    expect(controls, "the chosen block has no control column at all").not.toBeNull();
    expect(controls!.className).toContain("opacity-100");
    expect(controls!.className).not.toMatch(/(^|\s)opacity-0(\s|$)/);
    view.unmount();
  });

  it("stay out of the way on a block nobody chose", () => {
    /* THE INSTRUMENT. Without this the assertion above passes on a component that always paints
       them, which is a different design and not the one her §5 describes. */
    const view = draw(null);
    expect(controlsOf("left")!.className).toMatch(/(^|\s)opacity-0(\s|$)/);
    view.unmount();
  });

  it("stand top-left on the block, on every block, whatever the window (her 2.1 of 19 September 2026)", () => {
    /* ONE RULE. The two previous rules read her drawing for two forms — the margin beside a block
       at the content column's right edge, the block's own top-right corner otherwise — and were
       right about the drawing and wrong about the screen: at 1320px the inspector stands over that
       corner, so the grip was covered on exactly the block a reader had just chosen. Her answer:
       top-left, unconditional. The left half and the right half of a row now read the same. */
    const view = draw("left");
    const left = controlsOf("left")!;
    const right = controlsOf("right")!;

    for (const controls of [left, right]) {
      expect(controls.style.left).toBe("6px");
      expect(controls.style.right).toBe("");
      expect(controls.className).toContain("top-[12px]");
      expect(controls.className).toContain("flex-row");
      expect(controls.className).not.toContain("flex-col");
    }
    view.unmount();
  });
});
