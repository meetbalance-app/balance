/**
 * The word under a tick — her F6 `as` (`1 aug · 15 aug`) and the `mrt apr mei` of her drawings.
 *
 * THE DEFECT: every category axis on the sheet printed the raw key, `2026-08` under the bars of a
 * Dutch sheet whose head read `augustus 2026`; the one formatter it went through only cut a long
 * name to twelve characters and an ellipsis, which her §5 forbids on paper. Measured on :3010,
 * 13 September.
 */
import { describe, expect, it } from "vitest";

import { axisTickLabel } from "./axis-tick-label";

describe("the word under a tick", () => {
  it("spells a month key as its short name alone", () => {
    /* The year stands beside the block title (`spanLabel`) or in the page head; her drawings put
       `mrt apr mei jun jul aug` under the bars and nothing else. Shape rather than a fixture: the
       name depends on the active language. */
    const label = axisTickLabel("2026-08");
    expect(label).not.toBe("2026-08");
    expect(label).not.toMatch(/\d/);
    expect(label).toMatch(/\p{L}{2,}/u);
  });

  it("spells a day key — and a week, which is keyed on its Monday — as `15 aug`", () => {
    const label = axisTickLabel("2026-08-15");
    expect(label).toContain("15");
    expect(label).not.toContain("2026");
    /* R13: never a month as a digit. Six languages answer the short form numerically and are
       re-asked; whichever language runs this, the month is a NAME. */
    expect(label.replace(/\d/g, "")).toMatch(/\p{L}{2,}/u);
  });

  it("leaves everything else whole — nothing on paper is cut off (§5)", () => {
    /* A year, a month number that is not one, a day that is not one, a category, the longest
       counterparty name on a real ledger: none is a period key, none is shortened — the old
       twelve-character cut is what this pins against. */
    for (const value of [
      "2026",
      "2026-13",
      "2026-13-01",
      "Groceries",
      "Woningstichting Domain Vastgoedbeheer B.V.",
      "week 12",
    ]) {
      expect(axisTickLabel(value)).toBe(value);
    }
    expect(axisTickLabel(null)).toBe("");
  });
});
