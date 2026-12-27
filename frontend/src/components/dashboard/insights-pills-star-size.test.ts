import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

/**
 * ONE SIZE FOR THE STAR, ITS COUNTER, AND THE LABELS IN THE SAME ROW — her rule, and the reason it
 * needs a test of its own is that the type-ladder gate cannot see it.
 *
 * Both 11.5 and 13 are rungs, so a drift between them is a legal size in an illegal place: the
 * gate would pass a row whose counter is one rung under the labels beside it. That is exactly the
 * state this file was in until 10 September 2026.
 *
 * HER RULE, 9 September: a glyph standing ALONE is 16 in a box of 24; a glyph beside a word or a
 * number takes that neighbour's size. HER CORRECTION, 10 September, after the measurement went
 * back to her: *"De teller is de afwijking. De knop gaat naar 13."* Her reason is the row — 11.5 is
 * the ladder's secondary text, the sentence under an answer, and a `+14` in a pill is not
 * secondary text but the figure the pill exists for.
 *
 * IT READS THE SOURCE RATHER THAN A RENDER, and deliberately: the counter only exists when more
 * notifications arrive than the row can hold, so a rendered assertion would need a fixture built
 * to produce an overflow — a test about how many alerts fit, wearing the clothes of a test about
 * size. What is under test is a written decision, and it is written here.
 */
const SOURCE = readFileSync("src/components/dashboard/insights-pills.tsx", "utf8");

/** The `+{n}` button that carries the star, and the label inside an ordinary pill. */
const COUNTER = /className="inline-flex h-\[24px\][^"]*?text-\[(\d+(?:\.\d+)?)px\]/;
const PILL_LABEL = /className="truncate whitespace-nowrap text-\[(\d+(?:\.\d+)?)px\]/;

describe("the star, its counter and the row they sit in", () => {
  it("puts the hidden-count button on the same size as the pill labels beside it", () => {
    const counter = SOURCE.match(COUNTER);
    const label = SOURCE.match(PILL_LABEL);

    // Both halves are asserted to EXIST first: two regexes that stop matching would agree about
    // nothing at all and this case would pass on a file that no longer has a row in it.
    expect(
      counter,
      "the hidden-count button's size is no longer where this test reads it",
    ).not.toBeNull();
    expect(label, "the pill label's size is no longer where this test reads it").not.toBeNull();
    expect(counter![1]).toBe(label![1]);
  });

  it("draws the star at that same size, because it stands beside a number", () => {
    const size = SOURCE.match(COUNTER)![1];
    expect(SOURCE).toContain(`width="${size}"`);
    expect(SOURCE).toContain(`height="${size}"`);
  });
});
