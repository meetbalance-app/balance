/**
 * The page count is a figure on the page — `n / totaal` in every footer (§4) — so it is measured.
 *
 * It is also the figure most likely to be wrong without anyone noticing: nothing about pagination
 * shows up in a diff, and a sheet that reserves less room for its head than it draws breaks one
 * line later on paper than the screen said it would.
 */
import { describe, expect, it } from "vitest";

import type { ReportTemplateConfig } from "@/lib/types";

import {
  HEAD_GAP,
  PAPER,
  PAPER_MARGIN,
  REPORT_HEAD_HEIGHT,
  RUNNING_HEAD_HEIGHT,
  ROW_GAP,
  ROW_HEIGHT,
  bandOf,
  footprintOf,
  rowsThatFit,
  layoutFittedToRows,
  maxGridHeight,
  paginateFittedToRows,
  contentHeightOf,
  fitZoom,
  paginate,
  rowsOf,
  insertPageAfter,
  movePage,
  pagesOf,
  pagesWithBlock,
  removePage,
  PANEL_LANE,
} from "./report-paper";

/** `h` rows tall, `w` columns wide, on grid row `y`. */
function slot(widgetId: string, y: number, w = 12, h = 5) {
  return { widgetId, x: 0, y, w, h };
}

describe("the sheet", () => {
  it("is A4 at 96dpi with a 2cm margin — her §4, to the pixel", () => {
    expect([PAPER.a4.width, PAPER.a4.height]).toEqual([794, 1123]);
    expect([PAPER.letter.width, PAPER.letter.height]).toEqual([816, 1056]);
    expect(PAPER_MARGIN).toBe(76);
    // M2: a full-row block is 642px on A4 — 794 − 2×76.
    expect(PAPER.a4.width - 2 * PAPER_MARGIN).toBe(642);
  });

  it("gives page 1 less room than the rest, because it carries the report head", () => {
    const first = contentHeightOf("a4", 1);
    const later = contentHeightOf("a4", 2);
    expect(later - first).toBe(REPORT_HEAD_HEIGHT - RUNNING_HEAD_HEIGHT);
    /* NO FOOTER TERM, AND THE HEAD'S GAP IS IN IT. Her sheets put the footer in the bottom margin
       (`position:absolute; bottom:44px`, eighteen of eighteen) and put 22px between the head's rule
       and the first block. Both are now the same number twice: reserved here, drawn on the sheet. */
    expect(first).toBe(1123 - 2 * 76 - REPORT_HEAD_HEIGHT - HEAD_GAP);
  });
});

describe("which block lands on which sheet", () => {
  it("groups slots that share a row and measures the row by its tallest block", () => {
    const rows = rowsOf([slot("a", 0, 6, 3), slot("b", 0, 6, 5), slot("c", 5, 12, 2)]);
    expect(rows.map((row) => row.slots.length)).toEqual([2, 1]);
    expect(rows[0]!.height).toBe(5 * ROW_HEIGHT + 4 * ROW_GAP);
    expect(rows[1]!.height).toBe(2 * ROW_HEIGHT + 1 * ROW_GAP);
  });

  it("never splits a row, and starts a new sheet when the next one does not fit", () => {
    // Three rows of 354px: 354 + 16 + 354 = 724 fits in 787; a third would be 1094 and does not.
    const pages = paginate([slot("a", 0), slot("b", 5), slot("c", 10)]);
    expect(
      pages.map((page) => page.rows.flatMap((row) => row.slots.map((s) => s.widgetId))),
    ).toEqual([["a", "b"], ["c"]]);
    expect(pages.map((page) => page.number)).toEqual([1, 2]);
  });

  it("scales a row taller than a whole page rather than cutting it (§5)", () => {
    // 7 rows = 7×58 + 6×16 = 502px, still under a page. Force the case with a deliberate giant.
    const giant = { widgetId: "big", x: 0, y: 0, w: 12, h: 40 };
    const pages = paginate([giant, slot("after", 100)]);
    expect(pages[0]!.scale).toBeLessThan(1);
    expect(pages[0]!.scale).toBeGreaterThan(0);
    expect(pages[0]!.rows[0]!.slots[0]!.widgetId).toBe("big");
    // And it did not take the next block down with it.
    expect(pages[1]!.rows[0]!.slots[0]!.widgetId).toBe("after");
  });

  it("always yields at least one sheet, so an empty report is still a document", () => {
    expect(paginate([]).length).toBe(1);
  });
});

describe("the panel never lies over the sheet — her M5, on one lane", () => {
  /* THE DEFECT THIS HOLDS SHUT, in her own numbers: the right edge of the sheet sat at 545 + V/2
     and the left edge of the inspector at V − 308, so below 1706px the panel lay OVER the paper —
     133px at 1440, 213px at 1280, of which 137px over the text column, exactly where a table
     right-aligns its amounts.

     THE ANSWER IS NO LONGER A RESERVATION BUT A LANE. One panel column instead of two, inside the
     column the rest of the app uses, so there is nothing to reserve and nothing to float. The
     arithmetic that has to hold is the same either way: whatever the window, what is left over is
     a whole sheet. */
  /* HER §28 REACHED 100% AT 1706, or at 1280 with the library shut behind its door. One lane makes
     that true at her floor of 1180, and this is the assertion that says so. */
  it("leaves a full-size A4 beside the lane at her 1180 floor", () => {
    // The page column there is the window less the shell's 26px inset on each side; the lane and
    // its 24px gap come off that. `PANEL_LANE` is the width the studio draws the lane at.
    expect(1180 - 2 * 26 - PANEL_LANE - 24).toBeGreaterThanOrEqual(PAPER.a4.width);
  });
});

describe("a block is as tall as its content, and no taller — her ANTWOORD-blokgrootte", () => {
  /* "Het bloktype bepaalt zijn eigen voetafdruk … een blok is zo hoog als zijn inhoud, en niet
     hoger." Four rows for every type was the opening bid before anything had been measured, and it
     was wrong in both directions at once. */
  it("gives a flow ledger the five rows its two columns need", () => {
    expect(footprintOf("sankey")).toEqual({ w: 12, h: 5 });
  });

  it("and a donut three, because a ring does not grow usefully", () => {
    expect(footprintOf("pie")).toEqual({ w: 6, h: 3 });
    expect(footprintOf("radar")).toEqual({ w: 6, h: 3 });
  });

  it("leaves a chart on four — a head, a drawing and its ledger", () => {
    expect(footprintOf("bar")).toEqual({ w: 6, h: 4 });
    expect(footprintOf("line")).toEqual({ w: 6, h: 4 });
  });

  it("keeps her full-row rule where she states it", () => {
    for (const type of ["sankey", "statement", "table"]) {
      expect(footprintOf(type).w, type).toBe(12);
    }
  });
});

describe("passend", () => {
  it("shrinks to the lane and never magnifies on its own (§28)", () => {
    expect(fitZoom(712)).toBeLessThan(1);
    expect(fitZoom(712)).toBeCloseTo(0.89, 2);
    expect(fitZoom(1200)).toBe(1);
    expect(fitZoom(0)).toBe(1);
  });

  /* TWO STATES, WHERE THERE WERE FOUR. `roomy` and `narrow` answered "is there room for the second
     lane" and "should the library become a door"; with one lane there is neither. Her floor is the
     one threshold that survives, and it is the only one that ever described the reader's window
     rather than our own arrangement of it. */
  it("names the one threshold that is left", () => {
    expect(bandOf(1920)).toBe("normal");
    expect(bandOf(1180)).toBe("normal");
    expect(bandOf(1179)).toBe("stacked");
    expect(bandOf(360)).toBe("stacked");
  });
});

describe("pages a reader manages — her §21", () => {
  const LAYOUT = [slot("a", 0), slot("b", 5), slot("c", 10)];
  const CONFIG = {
    layout: LAYOUT,
    widgets: [{ id: "a" }, { id: "b" }, { id: "c" }],
  } as unknown as ReportTemplateConfig;

  it("derives an assignment from the flow until somebody edits one", () => {
    expect(pagesOf(CONFIG)).toEqual([["a", "b"], ["c"]]);
    const assigned = { ...CONFIG, pages: [["a"], ["b", "c"]] };
    expect(pagesOf(assigned)).toEqual([["a"], ["b", "c"]]);
  });

  it("puts a new block behind its anchor on that sheet, or at the end of the last sheet", () => {
    /* Measured 13 September (§7 row 86): a block added after the reader arranged the pages stood
       on no sheet at all — in the count, not on the paper. */
    expect(pagesWithBlock([["a"], ["b", "c"]], "n", "b")).toEqual([["a"], ["b", "n", "c"]]);
    expect(pagesWithBlock([["a"], ["b", "c"]], "n", null)).toEqual([["a"], ["b", "c", "n"]]);
    // An anchor that is on no sheet falls through to the last one.
    expect(pagesWithBlock([["a"], ["b", "c"]], "n", "zz")).toEqual([["a"], ["b", "c", "n"]]);
    // A flowed report stays flowed.
    expect(pagesWithBlock(undefined, "n", null)).toBeUndefined();
  });

  it("inserts an EMPTY page, which is the whole reason the field exists", () => {
    const pages = insertPageAfter(pagesOf(CONFIG), 0);
    expect(pages).toEqual([["a", "b"], [], ["c"]]);
    /* And the sheet is really drawn: an empty page is a page in the pagination, not a gap the
       flow would silently close. */
    const drawn = paginate(LAYOUT, "a4", pages);
    expect(drawn.length).toBe(3);
    expect(drawn[1]!.rows).toEqual([]);
    expect(drawn[2]!.number).toBe(3);
  });

  it("moves a page, and refuses to move it off either end", () => {
    const pages = pagesOf(CONFIG);
    expect(movePage(pages, 1, 0)).toEqual([["c"], ["a", "b"]]);
    expect(movePage(pages, 0, -1)).toBe(pages);
    expect(movePage(pages, 1, 2)).toBe(pages);
  });

  it("removes a page without touching the others", () => {
    expect(removePage(pagesOf(CONFIG), 0)).toEqual([["c"]]);
  });

  it("never mutates what it was given — a page action is undoable", () => {
    const pages = pagesOf(CONFIG);
    const before = JSON.stringify(pages);
    insertPageAfter(pages, 0);
    movePage(pages, 0, 1);
    removePage(pages, 0);
    expect(JSON.stringify(pages)).toBe(before);
  });
});

/**
 * A BLOCK IS AS TALL AS ITS ROWS, and when its rows are longer than a sheet it breaks between them
 * — her §5: "alleen tabellen breken, tussen rijen, met herhaalde kolomkoppen, de totaalregel op het
 * vervolg en minimaal drie rijen na de breuk".
 *
 * The number this replaces was measured on the four household reports on 2 September: seven
 * counterparties printed, eighteen not, over 530px of blank paper on the same sheet.
 */
describe("a block that holds rows", () => {
  const fit = (rows: number, page?: (id: string) => number) =>
    layoutFittedToRows(
      [{ widgetId: "t", x: 0, y: 0, w: 12, h: 4 }],
      () => "table",
      () => rows,
      "a4",
      page,
    );

  it("is as tall as its rows, and not taller", () => {
    /* 33 head + 29 column heads + 7x28 = 258, which is five grid rows (74x5 - 40 = 330) and not
       four (256): a seven-row table did not fit the footprint it was given. */
    expect(fit(7)[0]!.h).toBe(5);
    /* And it shrinks: two rows do not deserve four, which is the other half of her sentence. */
    expect(fit(2)[0]!.h).toBe(3);
    /* ZERO ROWS IS NOT A SHORT TABLE, IT IS AN EMPTY BLOCK, and it is sized by her empty state
       rather than by the row arithmetic — which used to answer 2 here. Two grid rows are 132px,
       and after the block's own head and padding that leaves 75px of room for a box her
       `ANTWOORD-leeg-blok-selectie-ongedaan.md` draws at 104. The table looked tidy at 2 by
       accident; the flow map and the donut beside it, whose height comes from their type, stayed
       at 354 and 206 with the same eleven words in them. One unit, on every type. */
    expect(fit(0)[0]!.h).toBe(3);
  });

  it("only moves the types that have rows", () => {
    const layout = [
      { widgetId: "t", x: 0, y: 0, w: 12, h: 4 },
      { widgetId: "p", x: 0, y: 1, w: 6, h: 3 },
      { widgetId: "s", x: 6, y: 1, w: 6, h: 5 },
    ];
    const type = (id: string) => ({ t: "table", p: "pie", s: "sankey" })[id];
    const fitted = layoutFittedToRows(layout, type, () => 20);
    // 33 + 29 + 20x28 = 622, which is nine grid rows (74x9 - 40 = 626).
    expect(fitted[0]!.h).toBe(9);
    /* A donut has no rows and her flow ledger already measures five: neither is asked. */
    expect(fitted[1]!.h).toBe(3);
    expect(fitted[2]!.h).toBe(5);
  });

  it("leaves the stored height alone when nothing has been resolved yet", () => {
    const layout = [{ widgetId: "t", x: 0, y: 0, w: 12, h: 4 }];
    const fitted = layoutFittedToRows(
      layout,
      () => "table",
      () => undefined,
    );
    expect(fitted[0]).toBe(layout[0]);
  });

  it("does not write back — the height follows the period, so it is never stored", () => {
    const layout = [{ widgetId: "t", x: 0, y: 0, w: 12, h: 4 }];
    layoutFittedToRows(
      layout,
      () => "table",
      () => 25,
    );
    expect(layout[0]!.h).toBe(4);
  });
});

describe("a table longer than a sheet — her §5 continuation", () => {
  const windows = (rows: number) =>
    layoutFittedToRows(
      [{ widgetId: "t", x: 0, y: 0, w: 12, h: 4 }],
      () => "table",
      () => rows,
    );

  it("breaks between rows, and every row is drawn exactly once", () => {
    const slots = windows(120);
    expect(slots.length).toBeGreaterThan(1);
    let next = 0;
    for (const slot of slots) {
      expect(slot.rows, "every window says which rows it draws").toBeDefined();
      expect(slot.rows!.from).toBe(next);
      next = slot.rows!.to;
    }
    expect(next, "and together they are the whole table").toBe(120);
  });

  it("marks the first, the continuations and the one that closes it", () => {
    const slots = windows(120);
    expect(slots[0]!.continued).toBe(false);
    expect(slots.slice(1).every((slot) => slot.continued)).toBe(true);
    expect(slots.filter((slot) => slot.last)).toHaveLength(1);
    expect(slots.at(-1)!.last).toBe(true);
  });

  it("never leaves fewer than three rows after the break", () => {
    /* Her rule, and it bites exactly where a table is one row past a whole sheet: without it the
       continuation is a column head and a single line, which on paper reads as a mistake. */
    for (let rows = 1; rows <= 140; rows += 1) {
      const slots = windows(rows);
      if (slots.length < 2) continue;
      const last = slots.at(-1)!.rows!;
      expect(last.to - last.from, `${rows} rows`).toBeGreaterThanOrEqual(3);
    }
  });

  it("gives every window its own sheet, and never scales one", () => {
    const { pages } = paginateFittedToRows(
      [{ widgetId: "t", x: 0, y: 0, w: 12, h: 4 }],
      () => "table",
      () => 120,
    );
    expect(pages.length).toBeGreaterThan(1);
    expect(
      pages.every((page) => page.scale === 1),
      "a scaled table is under her 10,5px floor",
    ).toBe(true);
  });

  it("pushes what follows the table down, without touching the stored layout", () => {
    const layout = [
      { widgetId: "t", x: 0, y: 0, w: 12, h: 4 },
      { widgetId: "after", x: 0, y: 1, w: 12, h: 4 },
    ];
    const fitted = layoutFittedToRows(
      layout,
      (id) => (id === "t" ? "table" : "bar"),
      () => 120,
    );
    const after = fitted.find((slot) => slot.widgetId === "after")!;
    const table = fitted.filter((slot) => slot.widgetId === "t");
    expect(after.y).toBe(table.length);
    expect(layout[1]!.y, "the config is not written").toBe(1);
  });

  it("counts the rows a window can hold from the same numbers that size it", () => {
    expect(rowsThatFit(maxGridHeight("a4", 1))).toBeGreaterThan(0);
    expect(rowsThatFit(2)).toBeLessThan(rowsThatFit(6));
  });
});
