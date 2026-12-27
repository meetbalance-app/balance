import { describe, expect, it } from "vitest";

import { monthRoom, orbLevel, spentShare } from "./month-room";

/**
 * THE MONTH'S ROOM — one definition, and the reason it needed a module.
 *
 * The orb and the safe-to-spend card sit on the same board and answer the same question. The orb
 * used the designer's definition (`SPEC/orb-maandruimte.md`: room = safe now + spent this month);
 * the card used `safe_to_spend + monthly_burn`, a balance plus a six-month trimmed mean of past
 * expenses, and divided by that same mean to say how much of the month was used. So the card's
 * bar did not move when money was spent, and on a fresh install it printed "0% of your month's
 * room used" beside "97% of the month gone", over € 157 of spending.
 *
 * These tests pin the definition, the two refusals, and the one relation that makes a second copy
 * impossible to write without breaking something: the bar and the orb are complements.
 */

/** Her own fixture, from the spec and her delivered board. */
const SAFE = 3401.07;
const SPENT = 1902;

describe("the month's room", () => {
  it("is what was spendable at the start: what is left plus what has gone", () => {
    expect(monthRoom(SAFE, SPENT)).toBeCloseTo(5303.07, 6);
  });

  it("reconstructs the level her own orb stands at", () => {
    // 3401,07 / (3401,07 + 1902) = 64, and her delivered orb is drawn at niveau={64}.
    expect(Math.round(orbLevel(SAFE, SPENT))).toBe(64);
  });

  it("puts the card's fill and the orb's level on one number", () => {
    // Not "both are about 35 and 64" — exactly complementary, at every input, so the two
    // surfaces on one board cannot drift apart the way they had.
    for (const [safe, spent] of [
      [SAFE, SPENT],
      [700, 300],
      [0.01, 4000],
      [4000, 0.01],
    ] as const) {
      expect(spentShare(safe, spent)! + orbLevel(safe, spent)).toBeCloseTo(100, 9);
    }
  });

  it("takes the spend as a magnitude, whichever sign the caller holds it in", () => {
    // The summary endpoint returns expenses positive; the transaction rows are negative. A card
    // that hands over the raw sign would otherwise SHRINK the room by what was spent.
    expect(monthRoom(SAFE, -SPENT)).toEqual(monthRoom(SAFE, SPENT));
    expect(spentShare(SAFE, -SPENT)).toEqual(spentShare(SAFE, SPENT));
  });
});

describe("what it refuses to answer", () => {
  it("withholds the room when either term is withheld", () => {
    // WITHHELD IS NOT ZERO. `?? 0` on the left would draw a full bar, on the right an empty one —
    // two confident claims about a figure the server declined to compute.
    expect(monthRoom(null, SPENT)).toBeNull();
    expect(monthRoom(SAFE, null)).toBeNull();
    expect(spentShare(null, SPENT)).toBeNull();
    expect(spentShare(SAFE, null)).toBeNull();
  });

  it("withholds a NaN rather than passing it into a width", () => {
    expect(monthRoom(NaN, SPENT)).toBeNull();
    expect(spentShare(SAFE, NaN)).toBeNull();
  });

  it("withholds the share when there is no room, instead of printing 0%", () => {
    // The day-one case, and the one that made this visible: nothing safe and nothing spent is not
    // "0% used" — it is a month with nothing to say yet.
    expect(spentShare(0, 0)).toBeNull();
    expect(spentShare(-50, 0)).toBeNull();
  });

  it("keeps the orb's own contract, because a meter has to draw something", () => {
    // The orb has a `gedimd` state for "nothing to stand on" and needs a number for every other
    // case, so it takes `undefined` and answers 0. The card cannot use that shape: a bar drawn at
    // 0% is a claim. Pinned so the two contracts are not "tidied" into one.
    expect(orbLevel(undefined, undefined)).toBe(0);
    expect(orbLevel(0, 0)).toBe(0);
  });
});
