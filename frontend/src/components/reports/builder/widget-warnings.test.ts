/**
 * The parser is the whole of "the reason sits on the block it is about", so it is tested first.
 *
 * The strings are the planner's own, copied from `report_planner.py` rather than invented: an
 * extractor tested against a shape somebody imagined is an extractor tested against nothing.
 */
import { describe, expect, it } from "vitest";

import { unattributedWarnings, warningsByWidget } from "./widget-warnings";

/* Verbatim from report_planner.py — the two shapes it can emit. */
const NO_SCOPE =
  "Datasource 'merchant_volume' has no scope assignment; returning empty dataset for now. (widget_id=w3)";
const UNSUPPORTED = "Datasource 'crypto_flows' is not supported yet (widget_id=w5)";

describe("a planner warning finds its block", () => {
  it("takes the widget id off the sentence and keeps the reason", () => {
    const owned = warningsByWidget([NO_SCOPE, UNSUPPORTED]);
    expect([...owned.keys()]).toEqual(["w3", "w5"]);
    expect(owned.get("w3")).toBe(
      "Datasource 'merchant_volume' has no scope assignment; returning empty dataset for now.",
    );
    expect(owned.get("w3")).not.toContain("widget_id");
  });

  it("leaves a warning that names no block where it was", () => {
    const loose = "The window has no transactions at all.";
    expect(warningsByWidget([loose]).size).toBe(0);
    expect(unattributedWarnings([NO_SCOPE, loose])).toEqual([loose]);
  });

  it("keeps both when one block has two reasons, rather than the last one silently winning", () => {
    const owned = warningsByWidget([NO_SCOPE, "Something else went wrong (widget_id=w3)"]);
    expect(owned.get("w3")).toContain("no scope assignment");
    expect(owned.get("w3")).toContain("Something else went wrong");
  });

  it("is not fooled by an id-shaped tail in the middle of a sentence", () => {
    // The marker is written at the END. A sentence that mentions one mid-way is not an owner.
    const mid = "The block (widget_id=w9) could not be read, and neither could its neighbour.";
    expect(warningsByWidget([mid]).size).toBe(0);
    expect(unattributedWarnings([mid])).toEqual([mid]);
  });

  it("says nothing about an empty list, and does not invent an owner for an empty reason", () => {
    expect(warningsByWidget([]).size).toBe(0);
    expect(warningsByWidget(["(widget_id=w1)"]).size).toBe(0);
  });
});
