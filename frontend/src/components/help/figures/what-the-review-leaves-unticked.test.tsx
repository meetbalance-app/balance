import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { WhatTheReviewLeavesUnticked } from "./what-the-review-leaves-unticked";

/**
 * Her answer C1 of 25 September 2026, on her review B8: the middle dot in a row of the statement
 * stands between two en spaces (U+2002). A plain space at 11.5px is as wide as the dot itself, and
 * the row read as "12 Mar·Bakery·−6,40".
 */
/** Spelled by code point, so neither can pass for the other in the source. */
const EN = String.fromCharCode(0x2002);
const DOT = String.fromCharCode(0xb7);

describe("the rows of the statement drawing", () => {
  it("set every middle dot between en spaces, never plain ones", () => {
    const { container } = render(<WhatTheReviewLeavesUnticked />);
    const rows = Array.from(container.querySelectorAll("text"))
      .map((text) => text.textContent ?? "")
      .filter((text) => text.includes(DOT));

    expect(rows).toHaveLength(4);
    for (const row of rows) {
      expect(row.split(`${EN}${DOT}${EN}`)).toHaveLength(3);
      expect(row.includes(` ${DOT}`) || row.includes(`${DOT} `)).toBe(false);
    }
  });
});
