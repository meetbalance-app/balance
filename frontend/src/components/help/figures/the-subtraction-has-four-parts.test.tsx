/**
 * THE DRAWING BEHIND SAFE TO SPEND HAS FOUR PARTS (#1883), her answer of 1 October 2026: the page
 * says buffer minus bills minus card balances due, and the drawing showed three. The fourth part is
 * drawn as the others are, last in the row, and the drawing's own figures add up.
 */
import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import { TheSubtractionBehindSafeToSpend } from "./the-subtraction-behind-safe-to-spend";

const dollars = (text: string) => Number(text.replace(/[^\d]/g, ""));

describe("the subtraction behind safe to spend", () => {
  it("draws the buffer, the bills, the cards and the answer, in that order, and they add up", () => {
    const { container } = render(<TheSubtractionBehindSafeToSpend />);
    const texts = Array.from(container.querySelectorAll("text")).map((t) => t.textContent ?? "");
    const at = (label: string) => texts.indexOf(label);
    expect(at("Buffer")).toBeGreaterThan(-1);
    expect(at("Upcoming bills")).toBeGreaterThan(at("Buffer"));
    expect(at("Card balances due")).toBeGreaterThan(at("Upcoming bills"));
    expect(at("Safe to spend")).toBeGreaterThan(at("Card balances due"));
    const buffer = dollars(texts[at("Buffer") + 1]!);
    const bills = dollars(texts[at("Upcoming bills") + 1]!);
    const cards = dollars(texts[at("Card balances due") + 1]!);
    const safe = dollars(texts[at("Safe to spend") + 1]!);
    expect(buffer - bills - cards).toBe(safe);
    expect(container.querySelector("desc")?.textContent).toContain("open on a credit card");
  });
});
