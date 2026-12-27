/**
 * The rules the Insights charts place things by, each pinned to a number from her drawing or her
 * brief — so a change to a rule shows up here as a changed number rather than as a chart that
 * looks slightly different.
 */
import { describe, expect, it } from "vitest";

import {
  axisTicks,
  bandRect,
  clusterLabels,
  edgeAlign,
  gridAlpha,
  hoverIndex,
  linearScale,
  monthOrdinal,
  niceStep,
  pointAt,
  pointedThinYear,
  proportionalDomain,
  runs,
  slopeMovers,
  slopeScale,
  splitAtCrossings,
  spreadLabels,
  toPercent,
  yearsDomain,
} from "./geometry";

/** The "YYYY-MM" of a month ordinal, so a test can write a run of months as numbers. */
const month = (ordinal: number) =>
  `${Math.floor(ordinal / 12)}-${String((ordinal % 12) + 1).padStart(2, "0")}`;

describe("the axis", () => {
  it("steps by the first of 1, 2, 2.5 or 5 times a power of ten covering a quarter of the range", () => {
    expect(niceStep(400)).toBe(100);
    expect(niceStep(430)).toBe(200);
    expect(niceStep(900)).toBe(250);
    expect(niceStep(2000)).toBe(500);
    expect(niceStep(1.6)).toBeCloseTo(0.5);
  });

  it("does not divide by an empty range", () => {
    expect(niceStep(0)).toBe(1);
  });

  it("puts a tick on every multiple of the step inside the domain", () => {
    expect(axisTicks(0, 450)).toEqual([0, 200, 400]);
    expect(axisTicks(85, 212)).toEqual([100, 150, 200]);
  });
});

describe("the domains", () => {
  it("leaves 15% of the range below the years, never under zero, and 12% above", () => {
    const [lo, hi] = yearsDomain([100, 200]);
    expect(lo).toBeCloseTo(85);
    expect(hi).toBeCloseTo(212);
    const [floor, top] = yearsDomain([10, 200]);
    expect(floor).toBe(0);
    expect(top).toBeCloseTo(222.8);
  });

  it("opens a flat series instead of dividing by zero", () => {
    expect(yearsDomain([0, 0])).toEqual([0, 1]);
    expect(yearsDomain([100, 100])).toEqual([90, 110]);
  });

  it("pads by the value's size, so a negative net worth stays inside the plot", () => {
    const [lo, hi] = proportionalDomain([1000, 2000], 0.15, 0.04);
    expect(lo).toBeCloseTo(850);
    expect(hi).toBeCloseTo(2080);
    const [below, above] = proportionalDomain([-1000, 5000], 0.04, 0.02);
    expect(below).toBeCloseTo(-1040);
    expect(above).toBeCloseTo(5100);
  });
});

describe("labels", () => {
  it("pushes a label that touches the one above it down by the gap, in the order given", () => {
    expect(spreadLabels([100, 105, 300], 20, 28, 324)).toEqual([100, 120, 300]);
    expect(spreadLabels([300, 105, 100], 20, 28, 324)).toEqual([300, 120, 100]);
  });

  it("pulls the bottom label back into the plot and cascades the push upward", () => {
    expect(spreadLabels([310, 315, 320], 20, 28, 324)).toEqual([284, 304, 324]);
  });

  it("groups colliding slope labels around the mean of their lines", () => {
    expect(clusterLabels([100, 105, 300], 15, 18, 392)).toEqual([95, 110, 300]);
  });

  it("lets a group that grows into the next one take it in", () => {
    const ys = clusterLabels([100, 105, 118], 15, 18, 392);
    expect(ys[0]).toBeCloseTo(92.667, 2);
    expect(ys[1]! - ys[0]!).toBeCloseTo(15);
    expect(ys[2]! - ys[1]!).toBeCloseTo(15);
  });

  it("keeps a group inside the plot", () => {
    expect(clusterLabels([390, 391], 15, 18, 392)).toEqual([377, 392]);
  });
});

describe("the ribbon", () => {
  it("fills one piece per month while income stays above spending", () => {
    expect(splitAtCrossings([10, 12], [5, 6])).toEqual([
      {
        surplus: true,
        points: [
          [0, 10],
          [1, 12],
          [1, 6],
          [0, 5],
        ],
      },
    ]);
  });

  it("splits the fill where the lines cross, at the interpolated point", () => {
    expect(splitAtCrossings([10, 0], [0, 10])).toEqual([
      {
        surplus: true,
        points: [
          [0, 10],
          [0.5, 5],
          [0, 0],
        ],
      },
      {
        surplus: false,
        points: [
          [0.5, 5],
          [1, 0],
          [1, 10],
        ],
      },
    ]);
  });

  it("does not call a month that breaks even a shortfall", () => {
    expect(splitAtCrossings([10, 10], [10, 10.001]).map((piece) => piece.surplus)).toEqual([true]);
  });

  it("draws no area over a withheld month, and no shortfall for it (#1581)", () => {
    // Income withheld in the middle month: neither step that touches it has an area.
    expect(splitAtCrossings([10, null, 12], [5, 6, 6])).toEqual([]);
    // The steps on either side of it still fill: from the first month, and from the fourth.
    const pieces = splitAtCrossings([10, 12, null, 12, 13], [5, 6, 6, 6, 6]);
    expect(pieces.map((piece) => piece.points[0]![0])).toEqual([0, 3]);
  });
});

describe("the grid", () => {
  it("shades a month against its own normal: .1 at normal, up to .65 above, down to .03 below", () => {
    expect(gridAlpha(100, 100)).toBeCloseTo(0.1);
    // A month a missing rate left unmeasured has no ink, never the palest cell (#1748).
    expect(gridAlpha(null, 100)).toBeNull();
    expect(gridAlpha(null, null)).toBeNull();
    expect(gridAlpha(140, 100)).toBeCloseTo(0.65);
    expect(gridAlpha(300, 100)).toBeCloseTo(0.65);
    expect(gridAlpha(80, 100)).toBeCloseTo(0.065);
    expect(gridAlpha(60, 100)).toBeCloseTo(0.03);
  });

  it("claims nothing without a normal, and reads spending on a zero normal as above it", () => {
    expect(gridAlpha(50, null)).toBeCloseTo(0.1);
    expect(gridAlpha(0, 0)).toBeCloseTo(0.1);
    expect(gridAlpha(20, 0)).toBeCloseTo(0.65);
  });
});

describe("pointing and placing", () => {
  it("snaps the pointer to the nearest slot, clamped to the ends", () => {
    const step = 854 / 11;
    expect(hoverIndex(250, 500, 1000, 56, step, 12)).toBe(6);
    expect(hoverIndex(-20, 500, 1000, 56, step, 12)).toBe(0);
    expect(hoverIndex(600, 500, 1000, 56, step, 12)).toBe(11);
    expect(hoverIndex(10, 0, 1000, 56, step, 12)).toBeNull();
  });

  it("anchors a label flush to the edge it is near", () => {
    expect(edgeAlign(0.05)).toBe("start");
    expect(edgeAlign(0.5)).toBe("middle");
    expect(edgeAlign(0.9)).toBe("end");
  });

  it("maps values linearly and writes positions as CSS percentages", () => {
    expect(linearScale(0, 10, 100, 0)(5)).toBe(50);
    expect(toPercent(250, 1000)).toBe("25%");
  });
});

describe("net worth", () => {
  const series = Array.from({ length: 14 }, (_, i) => ({
    month: month(monthOrdinal("2025-08") + i),
    value: 100_000 + i * 1_000,
  }));

  it("reads a month without a snapshot from the last one before it", () => {
    const gapped = series.filter((p) => p.month !== "2026-03");
    expect(pointAt(gapped, "2026-03")?.month).toBe("2026-02");
    expect(pointAt(gapped, "2025-01")).toBeUndefined();
  });

  it("breaks the line where a month is missing", () => {
    expect(runs([0, 1, 2, 5, 6])).toEqual([
      [0, 1, 2],
      [3, 4],
    ]);
    expect(monthOrdinal("2026-01") - monthOrdinal("2025-12")).toBe(1);
  });
});

describe("the slope", () => {
  it("finds who grew and who shrank the most, and nobody when nothing moved", () => {
    const shares = [
      { id: "a", previous: 10, current: 14 },
      { id: "b", previous: 20, current: 12 },
      { id: "c", previous: 5, current: 5 },
    ];
    const { grower, shrinker } = slopeMovers(shares);
    expect(grower?.id).toBe("a");
    expect(shrinker?.id).toBe("b");
    expect(slopeMovers([shares[2]!])).toEqual({ grower: null, shrinker: null });
  });

  it("scales by the square root of the share, zero at the bottom", () => {
    const y = slopeScale([25, 100], 16, 384);
    expect(y(0)).toBe(384);
    expect(y(105)).toBeCloseTo(16);
    expect(y(105 / 4)).toBeCloseTo(200);
  });
});

describe("the band", () => {
  const y = (v: number) => 324 - v;

  it("grows a band thinner than the minimum about its own centre", () => {
    expect(bandRect(100, 101, y, 6, 28, 324)).toEqual({ y: 220.5, height: 6 });
  });

  it("keeps the grown band inside the plot", () => {
    expect(bandRect(0, 1, y, 6, 28, 324)).toEqual({ y: 318, height: 6 });
  });

  it("leaves a band that is tall enough as it is", () => {
    expect(bandRect(100, 200, y, 6, 28, 324)).toEqual({ y: 124, height: 100 });
  });
});

describe("pointedThinYear (her §3.2, #1666)", () => {
  const lines = [
    { year: 2026, y: 100, thin: false },
    { year: 2019, y: 140, thin: true },
    { year: 2018, y: 200, thin: true },
  ];

  it("points at the nearest thin line within 14 units", () => {
    expect(pointedThinYear(lines, 150)).toBe(2019);
    expect(pointedThinYear(lines, 190)).toBe(2018);
  });

  it("points at nothing further than 14 units away", () => {
    expect(pointedThinYear(lines, 170)).toBeNull();
  });

  it("leaves the pointer to a marked line that lies nearer than every thin one", () => {
    expect(pointedThinYear(lines, 110)).toBeNull();
  });

  it("points at nothing without lines", () => {
    expect(pointedThinYear([], 100)).toBeNull();
  });
});
