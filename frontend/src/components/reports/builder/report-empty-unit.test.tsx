/**
 * A month with nothing in it draws ONE unit, repeated — not four sizes of the same sentence.
 *
 * MEASURED ON :3010 on 2 September, September 2026 on the review ledger, nothing clicked: the four
 * blocks that drew nothing were 354, 280, 206 and 132 pixels tall, and the hairline corner inside
 * them 294, 220, 146 and 80. Every one of them said "Geen betalingen in deze periode" and no two
 * said it at the same size.
 *
 * HER RULE HAS BOTH HALVES. `ANTWOORD-leeg-blok-selectie-ongedaan.md` §1 draws the box at 104px —
 * "het blok houdt zijn titel, zijn haarlijn en zijn assen, en zegt binnen die assen wat er aan de
 * hand is" — and `ANTWOORD-blokgrootte.md` sizes the block around it: "een blok is zo hoog als zijn
 * inhoud, en niet hoger". A block holding one sentence is not five grid rows tall.
 *
 * WHY THE HEIGHT IS TESTED AND NOT LOOKED AT. The footprint is decided by TYPE, before any data
 * exists, so this only goes wrong on a period with no payments — which is the one period nobody
 * opens the builder on. Eleven rounds of looking never saw it; a September clock and one survey
 * did.
 */
import { describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";

import { BlockNotice } from "./report-block-notice";
import { footprintOf, layoutFittedToRows } from "./report-paper";

type Slot = { widgetId: string; x: number; y: number; w: number; h: number };

/** One block of each shape whose footprint is decided by its type rather than by its rows. */
const TYPES = ["sankey", "bar", "pie", "table", "statement", "line"] as const;

function layoutOf(types: readonly string[]): Slot[] {
  return types.map((_type, index) => ({
    widgetId: `w${index + 1}`,
    x: 0,
    y: index,
    w: 12,
    h: footprintOf(_type).h,
  }));
}

const typeOf = (id: string) => TYPES[Number(id.slice(1)) - 1];

describe("a block that drew nothing", () => {
  it("takes the same footprint whatever its type", () => {
    const fitted = layoutFittedToRows(layoutOf(TYPES) as never, typeOf, () => 0);
    const heights = new Set(fitted.map((slot) => slot.h));
    expect([...heights]).toEqual([3]);
  });

  it("is shorter than the footprint its type reserved, on every type that reserved more", () => {
    const before = layoutOf(TYPES);
    const after = layoutFittedToRows(before as never, typeOf, () => 0);
    for (const [index, type] of TYPES.entries()) {
      const reserved = footprintOf(type).h;
      if (reserved <= 3) continue;
      expect(after[index]!.h, `${type} kept its ${reserved}-row footprint`).toBeLessThan(reserved);
    }
  });

  it("keeps its type's footprint while nobody has asked yet", () => {
    /* `undefined` is not zero. A block waiting for its first answer holds the room its type
       reserved, so the sheet does not jump as the answers land. */
    const fitted = layoutFittedToRows(layoutOf(TYPES) as never, typeOf, () => undefined);
    expect(fitted.map((slot) => slot.h)).toEqual(TYPES.map((type) => footprintOf(type).h));
  });

  it("draws her 104px box and not the block's own height", () => {
    const { container } = renderWithI18n(
      <BlockNotice sentence="Geen betalingen in deze periode" reason="no_rows" />,
    );
    const box = container.querySelector("[data-block-notice]");
    expect(box).not.toBeNull();
    expect(box!.className).toContain("h-[104px]");
    expect(box!.className).not.toContain("h-full");
  });
});
