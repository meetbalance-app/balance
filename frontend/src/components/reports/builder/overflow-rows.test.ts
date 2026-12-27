/**
 * "+12 rijen niet zichtbaar · maak dit blok hoger" — her sentence, and its arithmetic (#688, `3c`).
 *
 * The point of these assertions is the DISTINCTION. The printed page already says "+N more", which
 * counts rows the datasource withheld; a taller block does not bring those back. This counts rows
 * that do not fit the box the reader dragged, and names the remedy. Conflating the two would be a
 * sentence that tells the reader to do something that cannot help.
 */
import { describe, expect, it } from "vitest";

import { measureHiddenContent, rowsBelowTheFold } from "./overflow-rows";

describe("counting what does not fit", () => {
  it("counts the rows that start below the fold", () => {
    // a 100px box, rows every 20px: those at 100 and 120 are out of view
    expect(rowsBelowTheFold(100, [0, 20, 40, 60, 80, 100, 120])).toBe(2);
  });

  it("counts nothing when everything fits", () => {
    expect(rowsBelowTheFold(200, [0, 20, 40])).toBe(0);
  });

  it("counts nothing when the box has no height yet", () => {
    // jsdom, a hidden tab, a card mid-mount: an unmeasured box must not claim a defect.
    expect(rowsBelowTheFold(0, [0, 20, 40])).toBe(0);
  });

  it("is independent of where the reader has scrolled", () => {
    // The claim is "this box is too short for this block", which does not change while scrolling.
    // The caller folds scrollTop back in, so the tops handed here are content-relative.
    expect(rowsBelowTheFold(100, [0, 20, 40, 60, 80, 100])).toBe(1);
  });
});

/** A box whose layout jsdom will not compute for us. */
function boxWith({
  scrollHeight,
  clientHeight,
  rowTops,
}: {
  scrollHeight: number;
  clientHeight: number;
  rowTops: number[];
}): HTMLElement {
  const box = document.createElement("div");
  Object.defineProperty(box, "scrollHeight", { value: scrollHeight });
  Object.defineProperty(box, "clientHeight", { value: clientHeight });
  Object.defineProperty(box, "scrollTop", { value: 0, writable: true });
  box.getBoundingClientRect = () => ({ top: 0 }) as DOMRect;
  box.append(rowsIn("table", rowTops));
  return box;
}

/** The same box, but the overflow lives in an `h-full` CHILD — which is what every visualization
 *  actually returns, and what made the outer box report that everything fits. */
function boxWithInnerScroller({
  innerScrollHeight,
  innerClientHeight,
  rowTops,
}: {
  innerScrollHeight: number;
  innerClientHeight: number;
  rowTops: number[];
}): HTMLElement {
  const box = document.createElement("div");
  Object.defineProperty(box, "scrollHeight", { value: 100 });
  Object.defineProperty(box, "clientHeight", { value: 100 });
  box.getBoundingClientRect = () => ({ top: 0 }) as DOMRect;

  const inner = document.createElement("div");
  Object.defineProperty(inner, "scrollHeight", { value: innerScrollHeight });
  Object.defineProperty(inner, "clientHeight", { value: innerClientHeight });
  Object.defineProperty(inner, "scrollTop", { value: 0, writable: true });
  inner.getBoundingClientRect = () => ({ top: 0 }) as DOMRect;
  inner.append(rowsIn("statement", rowTops));
  box.append(inner);
  return box;
}

/** Rows in the shape a given renderer draws them. */
function rowsIn(kind: "table" | "statement", rowTops: number[]): HTMLElement {
  if (kind === "statement") {
    const wrap = document.createElement("div");
    for (const top of rowTops) {
      const row = document.createElement("div");
      row.setAttribute("data-statement-kind", "line");
      row.getBoundingClientRect = () => ({ top }) as DOMRect;
      wrap.append(row);
    }
    return wrap;
  }
  const table = document.createElement("table");
  const body = document.createElement("tbody");
  for (const top of rowTops) {
    const tr = document.createElement("tr");
    tr.getBoundingClientRect = () => ({ top }) as DOMRect;
    body.append(tr);
  }
  table.append(body);
  return table;
}

describe("reading a live box", () => {
  it("says nothing at all when the content fits", () => {
    const box = boxWith({ scrollHeight: 90, clientHeight: 100, rowTops: [0, 20] });
    expect(measureHiddenContent(box)).toEqual({ clipped: false, rows: null });
  });

  it("names the number of rows that do not fit", () => {
    const box = boxWith({ scrollHeight: 300, clientHeight: 100, rowTops: [0, 40, 80, 120, 160] });
    expect(measureHiddenContent(box)).toEqual({ clipped: true, rows: 2 });
  });

  it("says something is cut off without a count when there are no rows to count", () => {
    // A chart. Claiming "+0 rows" would be false in a way the reader cannot check.
    const box = boxWith({ scrollHeight: 300, clientHeight: 100, rowTops: [] });
    expect(measureHiddenContent(box)).toEqual({ clipped: true, rows: null });
  });

  it("does not fire on a one-pixel rounding difference", () => {
    const box = boxWith({ scrollHeight: 101, clientHeight: 100, rowTops: [0] });
    expect(measureHiddenContent(box).clipped).toBe(false);
  });
});

describe("the overflow that is not the box's own", () => {
  it("finds a scrolling child, because every visualization returns one", () => {
    /* THE DEFECT THIS PINS. Each renderer returns an `h-full` shell that absorbs its own overflow,
       so the outer box measures scrollHeight === clientHeight and reports that everything fits —
       while the content is plainly cut off. Reading only the box made the whole sentence dead. */
    const box = boxWithInnerScroller({
      innerScrollHeight: 300,
      innerClientHeight: 100,
      rowTops: [0, 40, 80, 120, 160],
    });
    expect(measureHiddenContent(box)).toEqual({ clipped: true, rows: 2 });
  });

  it("counts a statement's lines, which the old selector could not see", () => {
    // `[data-statement-row]` matched nothing anywhere in the repository; the renderer emits
    // `data-statement-kind`. Three shipped presets lead with a statement.
    const box = boxWithInnerScroller({
      innerScrollHeight: 400,
      innerClientHeight: 100,
      rowTops: [0, 25, 50, 75, 100, 125, 150],
    });
    expect(measureHiddenContent(box).rows).toBe(3);
  });
});
