import { describe, expect, it } from "vitest";

import { measuredExtent } from "./utils";

/**
 * A GAP IS NOT A TROUGH — the two coercions this helper exists to stop, pinned as behaviour
 * rather than as intent. Both are silent in JavaScript and both are wrong in opposite ways: a
 * `null` drags the floor to zero, a `NaN` erases the chart.
 */
describe("measuredExtent", () => {
  it("ignores a null instead of letting it become zero", () => {
    expect(Math.min(...([40_000, null, 42_000] as unknown as number[]))).toBe(0);
    expect(measuredExtent([40_000, null, 42_000])).toEqual({ min: 40_000, max: 42_000 });
  });

  it("ignores a NaN instead of poisoning the whole domain", () => {
    expect(Number.isNaN(Math.max(40_000, NaN))).toBe(true);
    expect(measuredExtent([40_000, NaN, 42_000])).toEqual({ min: 40_000, max: 42_000 });
  });

  it("returns null when nothing was measured, which is not a domain of [0, 0]", () => {
    expect(measuredExtent([null, undefined, NaN])).toBeNull();
    expect(measuredExtent([])).toBeNull();
  });

  it("keeps a real zero, which is a measurement", () => {
    expect(measuredExtent([0, 5])).toEqual({ min: 0, max: 5 });
  });

  it("handles negatives, so a debt does not clamp to zero", () => {
    expect(measuredExtent([-1_200, null, 300])).toEqual({ min: -1_200, max: 300 });
  });
});
