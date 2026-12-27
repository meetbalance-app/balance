/**
 * A chart click reaches the row it landed on.
 *
 * THE DEFECT, and it shipped silently. `extractChartPayload` read `event.activePayload`, which
 * recharts 2 sent and recharts 3 does not. Its `state/externalEventsMiddleware.js` builds ONE
 * object for every external chart handler — `activeCoordinate`, `activeDataKey`, `activeIndex`,
 * `activeLabel`, `activeTooltipIndex`, `isTooltipActive` — and `activePayload` is not among them.
 * So the extractor returned null on every click, `onDrilldown` was never called, and the drilldown
 * was dead on all five cartesian charts from the moment the bump landed.
 *
 * WHY NOTHING CAUGHT IT. The drilldown suite beside this one asserts which datasources OFFER a
 * click; nothing asserted that taking one does anything. This drives the extractor with the shape
 * the library really sends, so it fails against a reader that expects the recharts 2 field — and
 * it fails against one that expects a NUMBER, which is the second half of the same mistake: the
 * combiner behind `activeIndex` returns `String(clampedIndex)`.
 */
import { describe, expect, it } from "vitest";

import { extractChartPayload } from "./report-print-document";

const ROWS = [
  { month: "2026-07", total: 120 },
  { month: "2026-08", total: 340 },
  { month: "2026-09", total: 90 },
];

/** What `externalEventsMiddleware` actually hands a chart handler — all six fields, no payload. */
function rechartsEvent(index: string | number | null) {
  return {
    activeCoordinate: { x: 12, y: 34 },
    activeDataKey: "total",
    activeIndex: index,
    activeLabel: "2026-08",
    activeTooltipIndex: index,
    isTooltipActive: index !== null,
  };
}

describe("a chart click finds its row", () => {
  it("resolves the stringified index recharts 3 sends", () => {
    expect(extractChartPayload(rechartsEvent("1"), ROWS)).toEqual(ROWS[1]);
  });

  it("resolves index zero, which is a real row and not an absence", () => {
    expect(extractChartPayload(rechartsEvent("0"), ROWS)).toEqual(ROWS[0]);
  });

  it("still resolves a numeric index, for the synchronisation path that builds one", () => {
    expect(extractChartPayload(rechartsEvent(2), ROWS)).toEqual(ROWS[2]);
  });

  it("unwraps __source, which is how the scatter carries its row", () => {
    const points = ROWS.map((row) => ({ x: 1, y: 2, __source: row }));
    expect(extractChartPayload(rechartsEvent("2"), points)).toEqual(ROWS[2]);
  });

  it("refuses an empty or absent index rather than drilling into the first row", () => {
    // `Number("")` and `Number(null)` are both 0. Without a guard before the conversion, a stray
    // event opens the first row of the table — a wrong answer, which is worse than none.
    for (const bad of ["", "  ", null]) {
      expect(extractChartPayload(rechartsEvent(bad), ROWS)).toBeNull();
    }
    expect(extractChartPayload({ isTooltipActive: false }, ROWS)).toBeNull();
  });

  it("refuses an index past the end of the array it was given", () => {
    expect(extractChartPayload(rechartsEvent("3"), ROWS)).toBeNull();
    expect(extractChartPayload(rechartsEvent("-1"), ROWS)).toBeNull();
    expect(extractChartPayload(rechartsEvent("1.5"), ROWS)).toBeNull();
  });

  it("refuses the recharts 2 shape, so a revert cannot pass quietly", () => {
    const old = { activePayload: [{ payload: ROWS[1] }] };
    expect(extractChartPayload(old, ROWS)).toBeNull();
  });
});
