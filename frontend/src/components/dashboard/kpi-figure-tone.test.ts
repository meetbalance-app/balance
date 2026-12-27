/**
 * The KPI strip's inks — the owner's ruling of 13 September 2026, one case per line.
 */
import { describe, expect, it } from "vitest";

import { figureTone } from "./kpi-figure-tone";

describe("figureTone", () => {
  it("income is always green — it only goes one way", () => {
    expect(figureTone("income", 4824)).toBe("text-income");
    expect(figureTone("income", 0.01)).toBe("text-income");
  });

  it("cashflow takes the colour of its sign", () => {
    expect(figureTone("savings", 1189)).toBe("text-income");
    expect(figureTone("savings", -412)).toBe("text-expense");
  });

  it("expenses render negative and keep the expense tone; a positive one stays ink", () => {
    // The tile passes `-expenses`, so this is the everyday case.
    expect(figureTone("expense", -3636)).toBe("text-expense");
    // A refund month — money coming back — is not income and takes no green.
    expect(figureTone("expense", 120)).toBe("text-text-primary");
  });

  it("zero and a withheld figure have no direction and keep the neutral ink", () => {
    for (const tone of ["income", "expense", "savings"] as const) {
      expect(figureTone(tone, 0)).toBe("text-text-primary");
      expect(figureTone(tone, null)).toBe("text-text-primary");
      expect(figureTone(tone, undefined)).toBe("text-text-primary");
    }
  });
});
