/**
 * The gate's two halves, held on fixtures: the rejected ladder is refused wherever it is spelled
 * (class string or style object), and every other literal is left alone — the gate asks about
 * A2, not about every radius on the builder.
 */
import { describe, expect, it } from "vitest";

import { LADDER, REJECTED, ladderIn, sitesIn } from "./check-radius-ladder.mjs";

describe("the radius ladder gate", () => {
  it("refuses 12 and 8 in a class string and in a style, and nothing else", () => {
    const source = [
      '<div className="rounded-[12px] p-2" />',
      '<div className="rounded-t-[8px]" style={{ borderRadius: 8 }} />',
      '<div className="rounded-[9px] rounded-card" style={{ borderRadius: "14px" }} />',
      '<span className="rounded-[6px] rounded-[2px] rounded-[3px]" />',
      "// rounded-[8px] in a comment is prose, not a surface",
    ].join("\n");
    const sites = sitesIn(source);
    expect(sites.map((s) => [s.line, s.px])).toEqual([
      [1, 12],
      [2, 8],
      [2, 8],
    ]);
  });

  it("reads her ladder out of the tokens and knows the two rejected values", () => {
    expect(ladderIn("  --r: 14px;\n  --r2: 9px;\n  --r3: 3px;\n")).toEqual(LADDER);
    expect([...REJECTED].sort()).toEqual([12, 8]);
  });
});
