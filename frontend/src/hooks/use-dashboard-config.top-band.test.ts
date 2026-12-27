import { describe, expect, it } from "vitest";

import { ALL_CARDS, MASONRY_CARDS, isTopBand, type CardId } from "./use-dashboard-config";

/**
 * THE BAND IS A LIST, AND THE DERIVATION HAS TO KEEP MATCHING IT.
 *
 * `isTopBand` is derived from the shape of `ALL_CARDS` rather than written out, so a card that
 * later joins the band is covered without anyone re-reading the rule. That is the property worth
 * having and it is also the risk: a derivation can drift from the thing it is meant to express
 * without any single edit looking wrong.
 *
 * So the LIST is asserted here and the derivation is the mechanism. If the two ever disagree,
 * this says which five the owner named — and the disagreement is the finding, not the drift.
 *
 * Her ruling of 16 August: these five stand above Transacties, carry the board's answer, and are
 * turned on and off in the cards modal alone. They take no card menu.
 */
const HER_FIVE: CardId[] = ["net_worth", "kpi_bar", "safe_to_spend", "cashflow", "spend_pulse"];

describe("the top band", () => {
  it("is exactly the five cards she named, in her order", () => {
    expect(ALL_CARDS.filter(isTopBand)).toEqual(HER_FIVE);
  });

  it("claims no masonry card", () => {
    expect(MASONRY_CARDS.filter(isTopBand)).toEqual([]);
  });

  it("does not claim Transacties, which is full-width but sits below the band", () => {
    /* The trap her own proposed test fell into: `band === "vol"` in kaarten.json is a TYPE SCALE
       ("vol = 17/20/14 met glyph 14"), not a position, so Transacties is "vol" because it is
       full-width — and her ijkpunt draws it below Geldstroom and Uitgavenpatroon. */
    expect(isTopBand("transactions")).toBe(false);
  });

  it("covers every card that is neither masonry nor below the band", () => {
    // The property that makes it a class rather than a list: nothing falls between the two.
    const unaccounted = ALL_CARDS.filter(
      (id) => !isTopBand(id) && !MASONRY_CARDS.includes(id) && id !== "transactions",
    );
    expect(unaccounted).toEqual([]);
  });
});
