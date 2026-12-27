/**
 * The board's state is a pill with two halves, and the half you are in is the filled one.
 *
 * IT WAS A SINGLE ROUND TOGGLE and this shape replaces it — her complete header of 9 September.
 * The thing worth asserting is not the geometry but the grammar: a single toggle draws the state
 * it is IN and is pressed to leave it, so a reader has to know which reading applies. Two halves
 * draw both, and `aria-pressed` says which one you are standing in.
 */
import { beforeEach, describe, expect, it } from "vitest";

import { renderWithI18n, screen, fireEvent } from "@/test/render";
import { RestModeProvider } from "@/hooks/use-rest-mode";
import { RestModeSwitch } from "@/components/dashboard/rest-mode-switch";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/dashboard.rest": NO_ANSWER }));

function render() {
  return renderWithI18n(
    <RestModeProvider>
      <RestModeSwitch />
    </RestModeProvider>,
  );
}

describe("the board's state", () => {
  it("draws both states, and marks the one you are in", () => {
    const { unmount } = render();
    const everything = screen.getByRole("button", { name: /everything/i });
    const zen = screen.getByRole("button", { name: /zen/i });

    // Nothing chosen yet, so the board rests — Zen is the default since 13 September 2026 — and
    // "Zen" is the pressed half.
    expect(zen.getAttribute("aria-pressed")).toBe("true");
    expect(everything.getAttribute("aria-pressed")).toBe("false");
    expect(zen.className, "the half you are in is filled").toContain("bg-chrome");
    expect(everything.className, "and the other one is not").toContain("bg-transparent");
    unmount();
  });

  it("moves the fill when the reader picks the other half", () => {
    /* Not "the button toggles": each half SETS a state rather than inverting one, which is what
       lets both be visible at once. Pressing the half you are already in must therefore be a
       no-op rather than a way out. */
    const { unmount } = render();
    fireEvent.click(screen.getByRole("button", { name: /everything/i }));
    expect(screen.getByRole("button", { name: /everything/i }).getAttribute("aria-pressed")).toBe(
      "true",
    );
    expect(screen.getByRole("button", { name: /everything/i }).className).toContain("bg-chrome");
    expect(screen.getByRole("button", { name: /zen/i }).className).toContain("bg-transparent");

    fireEvent.click(screen.getByRole("button", { name: /everything/i }));
    expect(
      screen.getByRole("button", { name: /everything/i }).getAttribute("aria-pressed"),
      "pressing the half you are in leaves you there",
    ).toBe("true");

    fireEvent.click(screen.getByRole("button", { name: /zen/i }));
    expect(
      screen.getByRole("button", { name: /zen/i }).getAttribute("aria-pressed"),
      "and the other half takes you back",
    ).toBe("true");
    unmount();
  });

  it("carries no hardcoded colour, which the shape it replaced did", () => {
    /* `#C2A25E` and `#8A6D3A` were the app's only hardcoded pair in a tsx source, built as she
       delivered them on 25 August for the ring that is now gone. A filled segment says "this one"
       out of the tokens. */
    const { container, unmount } = render();
    expect(container.innerHTML).not.toMatch(/#[0-9a-fA-F]{6}/);
    unmount();
  });

  it("draws its glyphs at 15 in a half of 29, because she named both", () => {
    /* THIS ASSERTION HAS SAID THREE DIFFERENT THINGS AND THE HISTORY IS THE POINT.

       It began at 15 in a 26 box, where the 15 was DERIVED from the pill: 26 minus 15 leaves 5.5px
       of air, which looked right. Her ruling of 9 September, question 15, retired that way of
       arriving at a number — *"een doos die om een eigen reden groter is mag zijn glyph niet
       meetrekken"* — and the glyphs went to 16, because a glyph standing ALONE is 16 in a box of
       24, everywhere.

       Her answer of 11 September puts these three buttons at 29 and their glyphs back at 15, and
       she anticipates the confusion in as many words: *"let op: het teken in deze drie knoppen
       blijft 15, niet de 18 uit de tabel hieronder."* Her drawing agrees — measured on her export,
       every one of the three glyphs is 15x15 in a 29x29 button. Prose and drawing together, later
       than the ruling they revise.

       THE RULE FROM 9 SEPTEMBER STILL STANDS and is why this test asserts the PAIR: the 15 is here
       because she names 15, never because 29 minus something looked right. A test on the glyph
       alone would still pass if somebody re-derived it from a box that had changed size. */
    const { unmount } = render();
    for (const name of [/everything/i, /zen/i]) {
      const half = screen.getByRole("button", { name });
      expect(half.className, "the half is 29 for its own reason").toContain("h-[29px]");
      const glyph = half.querySelector("svg");
      expect(glyph?.getAttribute("width"), "and the glyph does not follow it").toBe("15");
      expect(glyph?.getAttribute("height")).toBe("15");
    }
    unmount();
  });
});
