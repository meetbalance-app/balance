/**
 * Her section 25, and the two halves of it that were declared and never built.
 *
 *   "Elke verplaatsing noemt de bestemming, niet de handeling: *Geldstroom verplaatst naar pagina 2,
 *    positie 1 van 3*. Zonder bestemming moet je alsnog gaan kijken."
 *   "De boom: `main` de bouwer · `complementary` de bibliotheek · `toolbar` de paginachips ·
 *    `region` per vel · `article` per blok, gelabeld met titel en type · `status` de ongedaan-pil."
 *
 * WHAT WAS MISSING, measured on the tree before this: the work column between the two rails was a
 * bare `div`, so the page had two complementary regions and no main; every block was an `article`
 * with no accessible name, which reads as "article" six times over; and no move said anything at
 * all — the shortcut moved the block and the screen reader was told nothing, so a second press had
 * no way of knowing what the first had done.
 *
 * THE SENTENCE IS NOT PINNED HERE, the SHAPE is: the destination comes off the layout after the
 * move rather than from the key that was pressed, because `cmd-down` on the last block of a sheet
 * lands on the next one and a sentence built from the keystroke would call that "down".
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateConfig } from "@/lib/types";
import { LayoutGridCanvas } from "./layout-grid-canvas";
import { destinationOf } from "./move-announcement";

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === "undefined") {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
});

function block(id: string, title: string) {
  return {
    id,
    type: "table" as const,
    datasource: { key: "cashflow_by_category", dimensions: [], metrics: [], filters: {} },
    style: { title },
  };
}

const TWO_PAGES: ReportTemplateConfig = {
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "w2", x: 0, y: 4, w: 12, h: 4 },
    { widgetId: "w3", x: 0, y: 8, w: 12, h: 4 },
  ],
  widgets: [block("w1", "Money flow"), block("w2", "Merchants"), block("w3", "Balance")],
  pages: [["w1", "w2"], ["w3"]],
};

describe("what a move says out loud (§25, T4)", () => {
  it("names the destination — sheet, place on it, and how many are there", () => {
    expect(destinationOf(TWO_PAGES, "w2")).toEqual({ page: 1, position: 2, onPage: 2 });
    expect(destinationOf(TWO_PAGES, "w3")).toEqual({ page: 2, position: 1, onPage: 1 });
  });

  it("says nothing about a block that is not on the sheet", () => {
    /* A block deleted between the keystroke and the read has no destination, and inventing one
       ("page 1, position 1") would be a sentence about a place nothing is. */
    expect(destinationOf(TWO_PAGES, "gone")).toBeNull();
  });

  it("is read off the layout, so a move across a page boundary says so", () => {
    /* THE POINT OF MEASURING RATHER THAN COMPOSING: `w2` sits last on page 1, and moving it one
       step forward puts it on page 2. A sentence built from the key would say "down". */
    const moved: ReportTemplateConfig = {
      ...TWO_PAGES,
      pages: [["w1"], ["w2", "w3"]],
    };
    expect(destinationOf(moved, "w2")?.page).toBe(2);
  });
});

describe("the tree the sheet contributes (§25, T5)", () => {
  it("names every block with its title and its type", () => {
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={TWO_PAGES}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    const labels = Array.from(document.querySelectorAll("article[data-widget-id]")).map((node) =>
      node.getAttribute("aria-label"),
    );
    expect(labels.length, "the fixture must put the blocks on the sheets").toBe(3);
    for (const label of labels) {
      expect(label, "a block with no name reads as 'article'").toBeTruthy();
      expect(label, "title and type, not one of them").toContain("·");
    }
    expect(labels[0]).toBe("Money flow · Table");
    view.unmount();
  });

  it("gives each sheet a region with its own number", () => {
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={TWO_PAGES}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    const sheets = Array.from(document.querySelectorAll("[data-paper-page]")).map((node) =>
      node.getAttribute("aria-label"),
    );
    expect(sheets).toEqual(["Page 1 of 2", "Page 2 of 2"]);
    view.unmount();
  });

  it("puts the page chips in a toolbar", () => {
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={TWO_PAGES}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    expect(document.querySelector('[role="toolbar"]')).toBeTruthy();
    view.unmount();
  });
});

describe("one main, and it is not this one", () => {
  it("names the work column without claiming to be the page", () => {
    /* MEASURED ON THE RUNNING BUILDER, not read off this file: the work column was made a `main`
       to satisfy her tree, and the page then had TWO — `authenticated-layout.tsx` already wraps
       every screen in one. Two mains is invalid, and it leaves a reader's "skip to main" landing
       somewhere neither of them meant. Her tree assumes the builder owns the page; in this app the shell
       does, so the middle is a named region instead. */
    const studio = readFileSync(join(__dirname, "report-builder-studio.tsx"), "utf8");
    expect(studio).not.toMatch(/<main[\s>]/);
    expect(studio).toMatch(/<section\n\s+aria-label=\{t\("reports\.builderUi\.builderTab"\)\}/);
    const gate = readFileSync(join(__dirname, "../../layout/authenticated-layout.tsx"), "utf8");
    expect(gate, "the one this page actually has").toMatch(/<main[\s>]/);
  });
});

describe("a chart is a figure, and its legend is the caption (§25, T6)", () => {
  /* HER REASON FOR GIVING A CHART NO ALTERNATIVE TEXT is a caption that has to exist:
   *
   *   "Grafieken hoeven geen aparte alternatieve tekst. De legenda draagt op papier al elke reeks
   *    met zijn waarde (§12); diezelfde tekst is het bijschrift. Wat een schermlezer hoort, is wat
   *    er gedrukt staat — en het kan dus niet uit elkaar lopen."
   *
   * Measured on the running builder before this was built: ZERO figures and ZERO figcaptions on
   * the whole screen. So the argument for no alt text was resting on a caption that did not exist,
   * and a donut had no accessible name at all.
   *
   * A SOURCE TEST for the one thing that must not drift apart: the caption is the legend ITSELF and
   * never a second copy of it. Two elements holding the same text is exactly the divergence her
   * sentence forbids, and it is not a thing a rendered DOM can tell you about. */
  const DOC = readFileSync(join(__dirname, "report-print-document.tsx"), "utf8");

  it("wraps the donut in a figure", () => {
    /* THE ATTRIBUTE BETWEEN THE TAG AND THE CLASS IS THE POINT, not noise to match around: the
       donut now tells the box it may stand BESIDE its ledger rather than above it, and a container
       query decides. Matched with a pattern rather than a literal so the rule survives the next
       attribute. */
    expect(DOC).toMatch(/<figure[^>]*report-chart-shell-pie/);
  });

  it("makes the legend the caption rather than writing a second one", () => {
    /* THE CAPTION HOLDS THE LIST AND THE LINE UNDER IT. It used to BE the list; her donut carries
       one more thing — the sentence naming the whole its percentages are shares of — and that
       sentence belongs inside the caption, because it is part of what a reader who cannot see the
       donut has to hear. */
    expect(DOC).toContain('<figcaption className="report-chart-legend-wrap');
    // One legend list, one caption: a second `report-chart-legend-list` would be the copy that
    // can drift.
    expect(DOC.match(/report-chart-legend-list/g) ?? []).toHaveLength(1);
  });

  it("keeps the value in that caption, which is what makes it worth hearing", () => {
    expect(DOC).toContain("data-legend-value");
  });
});

describe("every chart is a figure, not only the donut (§25, T5)", () => {
  /* WHAT WAS MEASURED, on the source rather than on a render, because the claim is about which
     element the caption belongs to and a rendered chart library hides that behind its own wrapper.
     Before this: one figure on the whole screen (the donut) and four charts whose legend was the
     chart library's — a sibling of the SVG, not a caption, and carrying a series NAME with no room
     for the series' figure. Both halves of her rule failed, and only one of them was visible. */
  const DOC = readFileSync(join(__dirname, "report-print-document.tsx"), "utf8");
  const FIGURE = readFileSync(join(__dirname, "chart-figure.tsx"), "utf8");
  const LEDGER = readFileSync(join(__dirname, "paper-ledger.tsx"), "utf8");

  it("wraps the axis charts, the radar and the scatter", () => {
    for (const shell of ["generic", "radar", "scatter"]) {
      expect(DOC, `${shell} must be a figure`).toContain(
        `className="report-chart-shell report-chart-shell-${shell}"`,
      );
      expect(DOC, `${shell} must not still be a bare div`).not.toContain(
        `<div className="report-chart-shell report-chart-shell-${shell} `,
      );
    }
  });

  it("draws the printed flow as a ledger, which is why it is no longer a figure", () => {
    /* THIS ASSERTION IS INVERTED ON PURPOSE, AND THE REASON IS A CHANGE OF FACT. Her §25 asks that
       every CHART be a figure whose caption is its legend. The printed flow used to be a chart — a
       bar and nine steles — so it was one. It is now her two-column ledger: names down the left,
       amounts against each column's right edge, closing on `Totaal in`. A ledger is not a drawing
       and has no legend, so a `figure` with a `figcaption` here would be markup claiming a
       relationship that no longer exists.

       What §25 was protecting survives and is asserted where it now lives: every amount stands on
       the page as text beside its own name, which is exactly what the rule wanted a caption to
       guarantee for a picture. */
    expect(DOC).toContain('<div className="report-paper-flow');
    expect(DOC).not.toContain('<figure className="report-paper-flow');
    expect(
      DOC.match(/<PaperLedger/g) ?? [],
      "both of her columns are the same object",
    ).toHaveLength(2);
  });

  it("has no chart-library legend left to disagree with the caption", () => {
    /* THE ASSERTION THAT WOULD HAVE CAUGHT THE HALF-DONE VERSION. Leaving the old legend in place
       beside the new caption compiles, renders, and puts the same series on the page twice — once
       with its value and once without. Her whole reason for one text is that two texts drift. */
    expect(DOC).not.toContain("<Legend");
  });

  it("has no chart-library tooltip left to coerce an unmeasured value to zero (#788 rule 26)", () => {
    /* THE SEVEN TOOLTIP SITES LEFT WITH #772, and this is the assertion that keeps them out: a
       recharts `<Tooltip>` formats whatever it is handed, and a `null` handed to it printed
       "€ 0,00" beside a bar the sheet had drawn as a gap. The ledger and the bar label are the
       two places a value is printed now, and both go through `legendFigure` / `toNumber` →
       NOT_MEASURED. `<Tooltip` in the source is the whole regression. */
    expect(DOC).not.toContain("<Tooltip");
  });

  it("puts the value in the caption, through the sheet's own formatter", () => {
    /* THE CAPTION IS HER LEDGER NOW, so the marker moved with it — one component draws every
       label-left/amount-right list on the sheet, which is the only way they can share a right
       edge. `formatValue` is still the sheet's own formatter, passed in by the caller. */
    expect(FIGURE).toContain("<figcaption");
    expect(FIGURE).toContain("<PaperLedger");
    expect(FIGURE).toContain("value: formatValue(entry.key, entry.value)");
    expect(LEDGER).toContain("data-ledger-value");
  });
});

describe("what a change says out loud (§25, T4)", () => {
  /* Her rule is about WORD ORDER as much as content: name the destination, not the action. Three
     of the four sentences she writes out were missing — only the move spoke. A shortcut that
     changes the document silently cannot be pressed twice by someone who cannot see the sheet. */
  const STUDIO = readFileSync(join(__dirname, "report-builder-studio.tsx"), "utf8");

  it("says where an added block landed, not that one was added", () => {
    expect(STUDIO).toContain('announcePlacement(widget.id, "addedTo")');
  });

  it("names the way back when blocks go", () => {
    expect(STUDIO).toContain("blocksDeletedSaid");
  });

  it("says how much a deleted page took with it, and what is left", () => {
    expect(STUDIO).toContain("pageDeletedSaid");
  });
});
