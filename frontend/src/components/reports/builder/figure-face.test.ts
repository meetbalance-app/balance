import { describe, expect, it } from "vitest";

import { NOT_MEASURED } from "@/lib/utils";

import { figureFace } from "./figure-face";

describe("figureFace — her F13: the mark is not a figure", () => {
  it("hands a figure the amount face and its own ink", () => {
    expect(figureFace("€ 1.234,56")).toBe("num");
    expect(figureFace("€ 1.234,56", "text-income")).toBe("num text-income");
    expect(figureFace("−€ 12,00", false)).toBe("num");
    expect(figureFace("+50%", null)).toBe("num");
  });

  it("keeps the face and the figure's ink off the mark, and sets it in the muted ink", () => {
    expect(figureFace(NOT_MEASURED)).toBe("text-text-muted");
    expect(figureFace(NOT_MEASURED, "text-income")).toBe("text-text-muted");
    expect(figureFace(NOT_MEASURED, "text-text-primary")).not.toMatch(/\bnum\b/);
  });

  it("knows only her mark — a hyphen or a minus on its own is not it", () => {
    expect(figureFace("-")).toBe("num");
    expect(figureFace("−")).toBe("num");
    expect(figureFace("")).toBe("num");
  });
});
