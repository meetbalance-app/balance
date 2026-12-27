/**
 * THE PAGE MAY NOT MOVE SIDEWAYS WHEN THE SCROLLBAR COMES AND GOES.
 *
 * The owner reported it three times in one day and I measured "no shift" three times, because
 * headless Chromium uses overlay scrollbars and never reproduces it. What finally named it was his
 * own description: *"dan verschuift de hele header een paar pixels naar rechts en direct daarna
 * weer terug"*, and *"alles verschuift mee, het hele beeld"*.
 *
 * WHY THIS PAGE HAS A LAYOUT SCROLLBAR AT ALL. `::-webkit-scrollbar { width: 10px }` is declared
 * unscoped in `globals.css`. Styling that pseudo-element opts Chrome out of overlay scrollbars, so
 * every desktop reader gets a classic bar that takes ten real pixels of width. Lose it for a frame
 * and the content box grows by ten; a centred 1300px container then moves right by five, and back
 * when it returns.
 *
 * TWO CAUSES, AND NEITHER FIX COVERS BOTH:
 *   · navigation — a page that briefly fits the window has no scrollbar. `overflow-y: scroll`
 *     keeps the track whether it is needed or not, so the width cannot change.
 *   · a modal — `use-body-scroll-lock` sets `overflow: hidden`, and then there is no scrollbar to
 *     keep. `scrollbar-gutter: stable` reserves the space anyway.
 *
 * WHAT THIS FILE CANNOT SEE, said plainly because it is the reason the bug survived so long: it
 * reads declarations, not a rendered page. No test in this repo can reproduce the shift, because
 * the environment they all run in has no classic scrollbar to lose.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

const css = readFileSync(resolve(__dirname, "globals.css"), "utf8");
/* Declarations only: this file's own prose names every property it asserts about. */
const declarations = css.replace(/\/\*[\s\S]*?\*\//g, "");

describe("the scrollbar cannot move the page", () => {
  it("keeps the gutter reserved when a modal takes the scrollbar away", () => {
    /* ANY `html` block, not the last one. There are two of them now — the base rule and the
       desktop media rule below — and `blockOf` returns whichever comes last, which is the one
       that does NOT carry the gutter. An assertion that depends on which rule was written last
       is measuring the file's order rather than the stylesheet's meaning. */
    const htmlBlocks = [...declarations.matchAll(/(?:^|\n)\s*html\s*\{([^}]*)\}/g)].map(
      (m) => m[1] ?? "",
    );
    expect(htmlBlocks.length, "there must be an `html` rule to carry it").toBeGreaterThan(0);
    expect(
      htmlBlocks.some((b) => /scrollbar-gutter:\s*stable/.test(b)),
      "`use-body-scroll-lock` sets overflow:hidden, which removes the bar; only a reserved gutter keeps the width",
    ).toBe(true);
  });

  it("keeps the track on every desktop page, needed or not", () => {
    expect(
      declarations,
      "a page that fits the window loses its scrollbar and the layout steps sideways",
    ).toMatch(/@media\s*\(min-width:\s*768px\)\s*\{\s*html\s*\{[^}]*overflow-y:\s*scroll/);
  });

  it("leaves the phone's viewport lock alone", () => {
    /* The phone pins `html` to the viewport and scrolls an inner element — a PWA measure. An
       `overflow-y` without a floor would undo it, and the two rules are written so they cannot
       overlap at all: one stops at 767, the other starts at 768. */
    expect(declarations, "the phone lock must still exist").toMatch(
      /@media\s*\(max-width:\s*767px\)/,
    );
    expect(
      declarations.indexOf("@media (min-width: 768px)"),
      "the desktop rule comes after the phone lock, so neither can silently win",
    ).toBeGreaterThan(declarations.indexOf("@media (max-width: 767px)"));
  });

  it("compensates the modal's lost scrollbar rather than letting the page widen", () => {
    /* THE CASE `scrollbar-gutter` DOES NOT COVER. With the root's overflow hidden there is no
       scrollbar left for Chrome to reserve a gutter beside, so the ten pixels return to the
       content box and a centred container steps right by five. The lock measures the bar BEFORE
       hiding the overflow and pads the body by exactly that. */
    const lock = readFileSync(resolve(__dirname, "..", "lib", "use-body-scroll-lock.ts"), "utf8");
    expect(lock, "the bar has to be measured before it is taken away").toMatch(
      /innerWidth\s*-\s*document\.documentElement\.clientWidth[\s\S]*overflow\s*=\s*"hidden"/,
    );
    expect(lock, "and given back as padding").toMatch(/paddingRight\s*=\s*`\$\{bar\}px`/);
    expect(lock, "and restored on unlock").toMatch(/paddingRight\s*=\s*padWas/);
  });

  it("sizes the ground in vw, so the curve does not stretch when the bar goes", () => {
    /* A `fixed` background is sized against the viewport, which is measured WITHOUT the scrollbar.
       At `100%` the curve grew by ten pixels the moment a modal hid the overflow — the owner could
       watch it happen behind the blur. `vw` includes the bar and therefore does not move. */
    expect(
      declarations.includes("/ 100% "),
      "a percentage width on the ground follows the scrollbar; vw does not",
    ).toBe(false);
    expect(declarations).toMatch(/--grond-curve:[\s\S]{0,4000}?\/\s*100vw/);
  });

  it("still styles the scrollbar, which is what makes it a layout scrollbar in the first place", () => {
    /* NOT A COMPLAINT — the 10px bar is a design decision and the app draws its own thumb. This
       assertion exists so the NEXT reader finds the two facts together: the width above is only
       needed because of this rule, and deleting this rule would make both unnecessary. */
    expect(declarations).toMatch(/::-webkit-scrollbar\s*\{[^}]*width:\s*10px/);
  });
});
