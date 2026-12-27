import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";

import {
  CategorySwatch,
  CategoryTextureDefs,
  categoryFill,
  type TextureEntry,
} from "./category-texture";
import { getCategoryTexture } from "@/lib/colors";

/**
 * A legend chip must be painted the SAME way as the mark it keys.
 *
 * This encodes defect 18 (docs/rules/design-system.md). The chips used to be flat
 * `background: color` beside wedges drawn through `categoryFill`, and because a
 * pattern is mostly ground — hatch renders at 56.4% effective tone coverage,
 * stipple at 36.1% — the mark came out lighter than its own chip by more than a
 * whole rung of the ladder. Six of the twelve tone x texture combinations landed
 * nearer a NEIGHBOUR's chip than their own, identically in every candidate palette,
 * so a new palette would not have fixed it.
 *
 * The invariant is deliberately expressed as "same fill string as the mark" rather
 * than as a colour measurement: it holds for any palette, and it is what actually
 * broke.
 */
const TONE = "#a88c5c"; // Papier --c3, the worst case (stippled it sat ΔE 1.2 from the c4 chip)

// The swatch's own rect is the DIRECT child of the svg — `rect` alone would match the
// one inside the pattern definition, which really is painted the flat tone and would
// make every assertion below read backwards.
const swatchRect = (c: Element) => c.querySelector("svg > rect");
const fillOf = (el: Element | null) => el?.getAttribute("fill");

function renderSwatch(props: Parameters<typeof CategorySwatch>[0]) {
  const { container } = render(<CategorySwatch {...props} />);
  return container;
}

describe("CategorySwatch", () => {
  it.each(["solid", "hatch", "stipple"] as const)(
    "paints a %s chip with the same fill the mark gets",
    (texture) => {
      const container = renderSwatch({
        idPrefix: "p",
        id: "cat_groceries",
        color: TONE,
        texture,
      });
      expect(fillOf(swatchRect(container))).toBe(categoryFill("p", "cat_groceries", TONE, texture));
    },
  );

  it.each(["hatch", "stipple"] as const)(
    "does NOT paint a %s chip with the flat tone — that is the defect",
    (texture) => {
      const container = renderSwatch({ idPrefix: "p", id: "cat_groceries", color: TONE, texture });
      expect(fillOf(swatchRect(container))).not.toBe(TONE);
      expect(fillOf(swatchRect(container))).toMatch(/^url\(#/);
    },
  );

  it("emits the pattern it references, so the url() resolves", () => {
    const container = renderSwatch({
      idPrefix: "p",
      id: "cat_groceries",
      color: TONE,
      texture: "hatch",
    });
    const ref = fillOf(swatchRect(container))?.match(/^url\(#(.+)\)$/)?.[1];
    expect(ref).toBeTruthy();
    expect(container.querySelector(`pattern#${CSS.escape(ref!)}`)).not.toBeNull();
  });

  it("falls back to the canonical texture when the caller does not pass one", () => {
    const id = "cat_shopping"; // curated as hatch
    const container = renderSwatch({ idPrefix: "p", id, color: TONE });
    expect(fillOf(swatchRect(container))).toBe(categoryFill("p", id, TONE, getCategoryTexture(id)));
  });

  it("keeps a displaced texture rather than re-deriving it from the id", () => {
    // series-identity may displace a series off its canonical slot; the chip must
    // follow the mark, not the hash, or it keys to a texture nothing drew.
    const id = "cat_shopping";
    const displaced = "stipple" as const;
    expect(getCategoryTexture(id)).not.toBe(displaced);
    const container = renderSwatch({ idPrefix: "p", id, color: TONE, texture: displaced });
    expect(fillOf(swatchRect(container))).toBe(categoryFill("p", id, TONE, displaced));
  });

  it("only strokes when asked, so it can match an unstroked mark", () => {
    const bare = renderSwatch({
      idPrefix: "p",
      id: "cat_groceries",
      color: TONE,
      texture: "hatch",
    });
    expect(swatchRect(bare)?.getAttribute("stroke")).toBeNull();

    const outlined = renderSwatch({
      idPrefix: "q",
      id: "cat_groceries",
      color: TONE,
      texture: "hatch",
      stroke: TONE,
    });
    expect(swatchRect(outlined)?.getAttribute("stroke")).toBe(TONE);
  });
});

describe("CategoryTextureDefs", () => {
  it("emits nothing for solid entries and one pattern per textured entry", () => {
    const entries: TextureEntry[] = [
      { id: "a", color: TONE, texture: "solid" },
      { id: "b", color: TONE, texture: "hatch" },
      { id: "c", color: TONE, texture: "stipple" },
    ];
    const { container } = render(
      <svg>
        <CategoryTextureDefs idPrefix="p" entries={entries} />
      </svg>,
    );
    expect(container.querySelectorAll("pattern")).toHaveLength(2);
  });

  it("de-duplicates repeated ids so one key cannot emit two patterns", () => {
    const entries: TextureEntry[] = [
      { id: "b", color: TONE, texture: "hatch" },
      { id: "b", color: TONE, texture: "hatch" },
    ];
    const { container } = render(
      <svg>
        <CategoryTextureDefs idPrefix="p" entries={entries} />
      </svg>,
    );
    expect(container.querySelectorAll("pattern")).toHaveLength(1);
  });
});

/**
 * `check-palette.mjs` measures the identity capacity by compositing each tone toward
 * the surface at the coverage each pattern emits. It reads the geometry primitives out of
 * this component rather than keeping its own copy, so the two cannot drift — but nothing
 * about a wrong coverage number LOOKS wrong, so it is pinned here against the
 * geometry the patterns actually emit.
 */
describe("texture coverage", () => {
  /** Area-weighted fraction of TONE in one emitted pattern, read off its own attributes. */
  function coverageOf(texture: "hatch" | "stipple"): number {
    const { container } = render(
      <svg>
        <CategoryTextureDefs idPrefix="p" entries={[{ id: "a", color: TONE, texture }]} />
      </svg>,
    );
    const pattern = container.querySelector("pattern")!;
    const attr = (selector: string, name: string) =>
      Number(pattern.querySelector(selector)!.getAttribute(name));
    const tile = Number(pattern.getAttribute("width"));
    const ink =
      texture === "hatch"
        ? attr("line", "stroke-width") / tile
        : (Math.PI * attr("circle", "r") ** 2) / tile ** 2;
    return ink + (1 - ink) * attr("rect", "opacity");
  }

  it("matches the area the emitted patterns actually cover with tone", () => {
    // hatch: a full-tile rect at 34% alpha, plus a 1.7-wide full-tone line on a 5-tile
    const hatchInk = 1.7 / 5;
    expect(coverageOf("hatch")).toBeCloseTo(hatchInk + (1 - hatchInk) * 0.34, 10);
    // stipple: a full-tile rect at 22% alpha, plus an r=1.2 full-tone dot on a 5x5 tile
    const stippleInk = (Math.PI * 1.2 ** 2) / 25;
    expect(coverageOf("stipple")).toBeCloseTo(stippleInk + (1 - stippleInk) * 0.22, 10);
  });

  it("orders solid > hatch > stipple — a pattern is mostly GROUND", () => {
    // The direction is the whole finding: texture composites a mark TOWARD the
    // surface, i.e. along lightness, the axis the tone ladder already spends. If this
    // ever inverts, the capacity reasoning in check-palette.mjs no longer holds.
    // Solid emits no pattern and is painted with the tone itself: coverage 1.
    expect(coverageOf("hatch")).toBeLessThan(1);
    expect(coverageOf("hatch")).toBeGreaterThan(coverageOf("stipple"));
    expect(coverageOf("stipple")).toBeGreaterThan(0);
  });
});
