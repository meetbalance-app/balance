/**
 * A reached savings goal says so on the phone too (#533).
 *
 * The phone branched on `on_track` alone, which has three values and no way to say "finished".
 * The backend sets `on_track = true` the moment the balance reaches the target, so a completed
 * goal read "On track" beside a ring at 100%.
 *
 * Both branches are pinned, because "always say reached" passes a test that only checks the
 * finished case — and the source-read below is what no value passed to the helper can see: that
 * the phone actually asks this function rather than keeping its own three-way test.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { goalVerdict } from "@/lib/goal-verdict";

const SOURCE = readFileSync(
  join(process.cwd(), "src/components/mobile/screens/mobile-dashboard.tsx"),
  "utf8",
);

describe("a savings goal's verdict", () => {
  it("calls a goal at its target reached", () => {
    expect(goalVerdict(1, true)).toBe("reached");
  });

  it("still gives the pace verdict just below the target", () => {
    expect(goalVerdict(0.99, true)).toBe("on-track");
    expect(goalVerdict(0.99, false)).toBe("behind");
    expect(goalVerdict(0.99, null)).toBe("unknown");
  });

  it("lets completion beat a pace nobody could measure", () => {
    // The case the phone got wrong in the other direction: a finished goal does not need a
    // measurable pace to be finished.
    expect(goalVerdict(1, null)).toBe("reached");
  });

  it("keeps a goal past its target reached rather than rolling over", () => {
    expect(goalVerdict(1.4, false)).toBe("reached");
  });

  it("has the phone ask this function", () => {
    expect(SOURCE).toContain("goalVerdict(");
    expect(
      SOURCE.includes("g.on_track === true\n"),
      "the phone still branches on on_track by itself, so it has no reached state",
    ).toBe(false);
  });
});
