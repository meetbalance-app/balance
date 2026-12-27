/**
 * The three rules a donut folds by, each held on its own — her cap (§20), her 3% floor (#190,
 * "ook bij Alles") and her F9, which is where this file began: the drawer coerced a row it could
 * not measure to a zero and dropped it, so a ring could silently disagree with its own legend.
 */
import { describe, expect, it } from "vitest";

import { foldPieSlices, measuredSlices } from "./pie-slices";

const slice = (key: string, value: number) => ({ name: key, key, value, __source: key });

describe("measuredSlices — a hole is not a zero", () => {
  it("keeps a row it could not measure apart, drops a zero as nothing to draw, ranks the rest", () => {
    const { slices, unmeasured } = measuredSlices([
      { name: "Groceries", key: "c1", value: -120, __source: 1 },
      { name: "Abroad", key: "c2", value: null, __source: 2 },
      { name: "Idle", key: "c3", value: 0, __source: 3 },
      { name: "Rent", key: "c4", value: 900, __source: 4 },
    ]);
    // Magnitudes, largest first: a spending datasource returns its amounts negative.
    expect(slices.map((item) => [item.key, item.value])).toEqual([
      ["c4", 900],
      ["c1", 120],
    ]);
    expect(slices.map((item) => item.__source)).toEqual([4, 1]);
    expect(unmeasured).toEqual([{ name: "Abroad", key: "c2" }]);
  });
});

describe("foldPieSlices — her cap, her floor, her bucket", () => {
  it("folds a share under 3% into the tail whatever the cap — even 'all'", () => {
    const all = [slice("a", 60), slice("b", 20), slice("c", 17), slice("d", 2), slice("e", 1)];
    const { head, tail } = foldPieSlices(all, all.length, true);
    expect(head.map((item) => item.key)).toEqual(["a", "b", "c"]);
    expect(tail.map((item) => item.key)).toEqual(["d", "e"]);
  });

  it("draws a share of exactly 3% on its own — the floor is 'under', not 'at'", () => {
    const { head, tail } = foldPieSlices([slice("a", 97), slice("b", 3)], 5, true);
    expect(head).toHaveLength(2);
    expect(tail).toEqual([]);
  });

  it("counts the Other wedge against the cap: five means four named and Other", () => {
    const nine = Array.from({ length: 9 }, (_, i) => slice(`c${i}`, 100 - i));
    const { head, tail } = foldPieSlices(nine, 5, true);
    expect(head).toHaveLength(4);
    expect(tail).toHaveLength(5);
  });

  it("gives up the head's last place to the tail when the floor alone makes one", () => {
    // Five slices at a cap of five, one under the floor: four named and Other, not five and Other.
    const five = [slice("a", 40), slice("b", 30), slice("c", 20), slice("d", 8), slice("e", 2)];
    const { head, tail } = foldPieSlices(five, 5, true);
    expect(head.map((item) => item.key)).toEqual(["a", "b", "c", "d"]);
    expect(tail.map((item) => item.key)).toEqual(["e"]);
  });

  it("leaves a short list alone", () => {
    const two = [slice("a", 60), slice("b", 40)];
    expect(foldPieSlices(two, 5, true)).toEqual({ head: two, tail: [] });
  });

  it("drops the tail when the bucket is off — the sub-3% slices with it, never drawn", () => {
    const three = [slice("a", 60), slice("b", 38), slice("c", 2)];
    const { head, tail } = foldPieSlices(three, 5, false);
    expect(head.map((item) => item.key)).toEqual(["a", "b"]);
    expect(tail).toEqual([]);
  });
});
