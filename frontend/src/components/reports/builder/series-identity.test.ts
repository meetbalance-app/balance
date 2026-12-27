import { describe, expect, it } from "vitest";

import { CATEGORY_MUTED_PALETTE, CATEGORY_NEUTRAL, getCategoryColor } from "@/lib/colors";
import {
  assignSeriesColors,
  assignSeriesIdentities,
  seriesColor,
  OTHER_IDENTITY,
  type SeriesIdentity,
} from "./series-identity";

const slot = (i: SeriesIdentity) => `${i.color}|${i.texture}`;

describe("assignSeriesIdentities", () => {
  it("gives every key a distinct tone+texture combination", () => {
    // Six arbitrary labels: the case the old index-based colouring got wrong, because
    // four tones modulo six repeated two of them.
    const keys = ["Albert Heijn", "Jumbo", "Lidl", "Aldi", "Plus", "Dirk"];
    const identities = assignSeriesIdentities(keys);

    expect(identities.size).toBe(keys.length);
    expect(new Set(keys.map((k) => slot(identities.get(k)!))).size).toBe(keys.length);
  });

  it("resolves a known category to the tone it wears everywhere else", () => {
    const identities = assignSeriesIdentities(["cat_groceries"]);
    expect(identities.get("cat_groceries")!.color).toBe(getCategoryColor("cat_groceries"));
  });

  it("is a function of the SET, not the order — re-sorting must not repaint", () => {
    const keys = ["cat_groceries", "cat_transport", "Bakker", "Tankstation", "cat_dining"];
    const forward = assignSeriesIdentities(keys);
    const reversed = assignSeriesIdentities([...keys].reverse());

    for (const key of keys) {
      expect(slot(reversed.get(key)!)).toBe(slot(forward.get(key)!));
    }
  });

  it("keeps identity stable when a series is added — the point of keying on entity", () => {
    // Colliding keys may be displaced when the set changes; a key whose canonical slot
    // is free must not move, which is what makes two reports comparable.
    const before = assignSeriesIdentities(["cat_groceries", "cat_transport"]);
    const after = assignSeriesIdentities(["cat_groceries", "cat_transport", "cat_dining"]);

    expect(slot(after.get("cat_groceries")!)).toBe(slot(before.get("cat_groceries")!));
    expect(slot(after.get("cat_transport")!)).toBe(slot(before.get("cat_transport")!));
  });

  it("survives duplicate keys without handing out two identities", () => {
    const identities = assignSeriesIdentities(["a", "a", "b"]);
    expect(identities.size).toBe(2);
    expect(slot(identities.get("a")!)).not.toBe(slot(identities.get("b")!));
  });

  it("still draws when asked for more series than there are combinations", () => {
    // 20 > 12. The caller should have capped; the fallback must duplicate a fill
    // rather than return undefined, which recharts renders as a black wedge.
    const keys = Array.from({ length: 20 }, (_, i) => `series-${i}`);
    const identities = assignSeriesIdentities(keys);

    expect(identities.size).toBe(keys.length);
    for (const key of keys) {
      const identity = identities.get(key)!;
      expect(identity.color).toMatch(/^#[0-9a-f]{6}$/i);
      expect(["solid", "hatch", "stipple"]).toContain(identity.texture);
    }
  });

  it("never hands a real series the flat neutral reserved for Other", () => {
    const keys = ["cat_groceries", "Bakker", "Tankstation", "Sportschool", "Boekhandel", "Kapper"];
    for (const identity of assignSeriesIdentities(keys).values()) {
      expect(identity.color).not.toBe(CATEGORY_NEUTRAL);
    }
  });

  it("treats a blank key as the aggregate rather than crashing", () => {
    expect(assignSeriesIdentities([""]).get("")).toEqual(OTHER_IDENTITY);
  });
});

describe("seriesColor", () => {
  it("is keyed on the name, so a series keeps its colour at any position", () => {
    /* THE CLAIM HAS TWO HALVES AND THE OLD ASSERTION HAD NEITHER. It read
       `expect(seriesColor("volume")).toBe(seriesColor("volume"))` — the same pure function against
       itself with the same argument, true of every deterministic implementation. Measured rather
       than argued (#736): with the body replaced by `() => "#000000"` this test came back
       `1 passed`, so it said nothing about keying, about names, or about position.

       "Keyed on the name" needs both directions. Same name, same colour — which is what the old
       line meant to say — AND the colour actually depending on the name, without which a constant
       passes the first half forever.

       NOT "all different", and that is measured too: the first repair asserted three names give
       three colours and went red on honest code. `seriesColor`'s own docstring says why — it is a
       hash into four tones, and "four tones and a hash collide about one time in four". A test
       that demands distinctness encodes a promise the function never made, which is the same
       defect as the tautology pointing the other way. What the function does promise is that the
       name decides, so the weakest true claim is the right one: over a spread of names, more than
       one colour appears. A constant cannot satisfy it; a colliding hash can. */
    expect(seriesColor("volume")).toBe(seriesColor("volume"));

    const spread = ["volume", "positions", "utilization_pct", "net", "count", "expense"];
    expect(
      new Set(spread.map(seriesColor)).size,
      "the colour has to depend on the name — a constant would pass the line above forever",
    ).toBeGreaterThan(1);
  });

  it("resolves inside the palette", () => {
    const inPalette = [...CATEGORY_MUTED_PALETTE, CATEGORY_NEUTRAL];
    for (const key of ["volume", "positions", "utilization_pct", ""]) {
      expect(inPalette).toContain(seriesColor(key));
    }
  });

  it("does NOT deconflict — which is why callers drawing a set must not use it", () => {
    // Four tones and a hash: two names collide roughly one time in four. `assets` and
    // `liabilities` are a real pair that did, in a net-worth widget. This asserts the
    // limitation rather than hiding it, so nobody reaches for the single-key helper
    // when they are colouring a group.
    expect(seriesColor("assets")).toBe(seriesColor("liabilities"));
  });
});

describe("assignSeriesColors", () => {
  it("separates series that differ only in texture — strokes cannot carry a pattern", () => {
    // The bug this exists for: `assets` and `liabilities` share Pale Sand. The identity
    // assignment leaves them alone when their textures differ, which is correct for a
    // pie and wrong for two lines.
    const identities = assignSeriesIdentities(["assets", "liabilities"]);
    const colors = assignSeriesColors(["assets", "liabilities"]);

    expect(identities.get("assets")!.color).toBe(identities.get("liabilities")!.color);
    expect(colors.get("assets")).not.toBe(colors.get("liabilities"));
  });

  it("gives four series four distinct tones", () => {
    const keys = ["assets", "liabilities", "utilization_pct", "positions"];
    expect(new Set(keys.map((k) => assignSeriesColors(keys).get(k))).size).toBe(4);
  });

  it("is order-independent", () => {
    const keys = ["assets", "liabilities", "utilization_pct"];
    const forward = assignSeriesColors(keys);
    const reversed = assignSeriesColors([...keys].reverse());
    for (const key of keys) expect(reversed.get(key)).toBe(forward.get(key));
  });

  it("repeats rather than returning undefined past the four tones", () => {
    const keys = Array.from({ length: 9 }, (_, i) => `series-${i}`);
    const colors = assignSeriesColors(keys);
    for (const key of keys) expect(colors.get(key)).toMatch(/^#[0-9a-f]{6}$/i);
  });
});
