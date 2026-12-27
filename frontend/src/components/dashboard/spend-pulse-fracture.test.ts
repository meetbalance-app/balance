/**
 * R33's threshold, pinned — the owner's ruling of 14 September 2026 on the running board at
 * August: one bar and hairlines. The fracture rule rescales the strip to the SECOND day when the
 * peak dwarfs it; her 0.20 protected the second bar alone (19px on the 93px band), and at
 * August's 0.246 the third bar stood 16px and the median day 7. A third is where it breaks now.
 *
 * Read off the source like `cashflow-bar-invariants.test.ts`, for the same reason: the number
 * lives in a guarded file behind hooks, and a render test would begin with a mock list that
 * breaks at the next hook. What is guarded is the RULE, and the rule is one comparison.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const raw = readFileSync(join(process.cwd(), "src/components/dashboard/spend-pulse.tsx"), "utf8");
const src = raw.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

describe("the fracture rule", () => {
  // Expected to fail while the guarded half (the applyscript) is pending; the stage script flips
  // it and refuses to commit while the word remains.
  it("breaks the scale when the second day is under a THIRD of the peak", () => {
    expect(src).toMatch(/const breaks = second > 0 && second \/ max < 1 \/ 3;/);
    expect(src).not.toMatch(/second \/ max < 0\.2;/);
  });
});
