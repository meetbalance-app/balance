/**
 * A sparkline is placed on TIME and breaks over a gap (#429).
 *
 * It took a bare `number[]`, so a day with no snapshot was not in the array at all: the line
 * joined the days either side of it and drew a slope nobody measured. The line's whole
 * justification is that every intermediate day was observed — over a gap that is exactly as untrue
 * as it is for the flat stretch of a manual account, which is the line the designer refused.
 *
 * HER RULING, recorded on the issue: place it on time, and let the line BREAK. No dotted stroke —
 * dotted already means future. She parked it until gaps were seen more than once; they were.
 *
 * Gaps are not exotic. A synced account mistyped as a card skips its daily snapshots until
 * corrected, and any day the box was off across the snapshot moment gaps EVERY account's series —
 * the backfill only runs for accounts with fewer than two snapshots, so an established account
 * keeps its holes.
 *
 * WHAT THESE ASSERTIONS READ. The component is `aria-hidden` by design, so there is nothing to
 * query by role or text; the `d` attribute of its paths IS the drawing. `M` starts a subpath, so
 * counting them counts the strokes, and the x of a point is what "placed on time" means.
 */
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Sparkline } from "./sparkline";

const WIDTH = 100;

function draw(points: { date: string; value: number }[]) {
  const { container } = render(
    <Sparkline points={points} width={WIDTH} height={40} strokeWidth={2} fill={false} />,
  );
  return Array.from(container.querySelectorAll("path")).map((p) => p.getAttribute("d") ?? "");
}

/** Every x in a path, in order. */
function xs(d: string): number[] {
  return [...d.matchAll(/[ML](-?[\d.]+),/g)].map((m) => Number(m[1]));
}

describe("a sparkline over a gap", () => {
  it("draws one unbroken stroke when every day was measured", () => {
    const paths = draw([
      { date: "2026-07-01", value: 100 },
      { date: "2026-07-02", value: 110 },
      { date: "2026-07-03", value: 120 },
    ]);
    expect(paths).toHaveLength(1);
    expect(paths[0]!.match(/M/g)).toHaveLength(1);
  });

  it("breaks rather than drawing through the days it has no value for", () => {
    // 1, 2 … then nothing until the 8th. The old version joined the 2nd to the 8th with a straight
    // line six days long and called it a trend.
    const paths = draw([
      { date: "2026-07-01", value: 100 },
      { date: "2026-07-02", value: 110 },
      { date: "2026-07-08", value: 60 },
      { date: "2026-07-09", value: 65 },
    ]);
    expect(paths, "two runs of measured days means two strokes").toHaveLength(2);
    for (const d of paths) {
      expect(d.match(/M/g), "each stroke starts once").toHaveLength(1);
    }
  });

  it("places each day on the date it belongs to, not on its position in the array", () => {
    // THE LOAD-BEARING ONE. Four measured days spanning 1 to 9 July, so the axis is eight days
    // wide. The 8th is seven days in and sits at seven eighths across, because that is where it
    // falls in TIME. Index spacing would put the third of four points at two thirds — 66.7 against
    // 87.5 — and that difference is the whole defect.
    const paths = draw([
      { date: "2026-07-01", value: 100 },
      { date: "2026-07-02", value: 110 },
      { date: "2026-07-08", value: 60 },
      { date: "2026-07-09", value: 65 },
    ]);
    const second = xs(paths[1]!);
    expect(second[0]).toBeCloseTo((7 / 8) * WIDTH, 1);
    expect(second[0]).not.toBeCloseTo((2 / 3) * WIDTH, 1);

    const first = xs(paths[0]!);
    expect(first[0]).toBe(0);
    expect(first[1]).toBeCloseTo((1 / 8) * WIDTH, 1);
  });

  it("draws nothing for a lone day with no neighbour", () => {
    // A measured day between two gaps has no slope to state. It is not an error and it is not a
    // dot: the run is one long and contributes no stroke. Owner's ruling, re-affirmed 25 August.
    //
    // FOUR POINTS, NOT THREE, and the fourth is the whole reason: what counts as a hole is read
    // from the series' own cadence, and two spacings cannot name one. Asked whether [4 days,
    // 1 day] means "daily with a hole" or "every four days", either answer is a guess. A run of
    // three consecutive days says the habit is daily, and only then is the 1st unambiguously
    // alone. The original fixture leaned on a hard-coded one-day cadence, which is the assumption
    // that lost this card half an account's history.
    const paths = draw([
      { date: "2026-07-01", value: 100 },
      { date: "2026-07-05", value: 120 },
      { date: "2026-07-06", value: 130 },
      { date: "2026-07-07", value: 125 },
      { date: "2026-07-08", value: 140 },
    ]);
    expect(paths).toHaveLength(1);
    // The 1st still sets the left edge of the axis — it was measured, it just has no stroke.
    expect(xs(paths[0]!)[0]).toBeCloseTo((4 / 7) * WIDTH, 1);
  });

  it("renders nothing at all from fewer than two measured days", () => {
    const { container } = render(<Sparkline points={[{ date: "2026-07-01", value: 100 }]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("scales to the days it measured, so a gap is not a trough", () => {
    // The box is scaled to min..max of the MEASURED days. A gap coerced to 0 by `Math.min(...)`
    // would drag the floor to zero and flatten both real points against the top.
    const paths = draw([
      { date: "2026-07-01", value: 100 },
      { date: "2026-07-02", value: 200 },
      { date: "2026-07-10", value: 100 },
      { date: "2026-07-11", value: 200 },
    ]);
    const ys = (d: string) => [...d.matchAll(/[ML]-?[\d.]+,(-?[\d.]+)/g)].map((m) => Number(m[1]));
    // 100 is the floor and 200 the ceiling, so the two runs occupy the full height each.
    expect(Math.min(...paths.flatMap(ys))).toBeCloseTo(2, 1);
    expect(Math.max(...paths.flatMap(ys))).toBeCloseTo(38 - 2 + 2, 0);
  });
});
