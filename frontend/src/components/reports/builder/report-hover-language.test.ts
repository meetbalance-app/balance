/**
 * Her hover language, and the two places ours did not speak it.
 *
 * THE THIRD LAYER OF HER STATES, measured on 1 September: 88 `style-hover` / `style-focus`
 * declarations across the seventeen drawings, which collapse to SIXTEEN distinct rules. Nothing in
 * her delivery implements them — `support.js` holds the string "hover" zero times — so they are a
 * specification rather than a behaviour, and the only way to compare is to read hers out of the
 * source and hover ours for real. A comparison harness kept outside this repository does that; the
 * findings it produced are what this file pins.
 *
 * WHAT CAME BACK, on 84 interactive elements of the running builder: our tint is her tint to the
 * byte (`--c-bg-tint` = #F7F4EF), our raised edge is her `--c-border-strong` (#D1CBBC), our focus
 * ring is her `--focus-ring` (#6B6357) at her 2px. The language is hers. Two rules were not:
 *
 *   1. THE DELETE BUTTON LIT UP EXACTLY LIKE THE DRAG HANDLE. Both carried `hover:bg-bg-tint`, so
 *      the only thing separating "move this block" from "delete this block" under the hand was a
 *      13px icon. Hers: "background:var(--c-warn-soft);color:var(--c-danger-text);border-color:
 *      var(--c-danger-text)" on the delete, and the quieter "border-color:var(--c-border-strong)"
 *      on the handle.
 *   2. THE PALETTE TILE REACHED FOR THE ACCENT AT 35% — the near-black ink diluted, a colour her
 *      hover language does not contain. Hers: "background:var(--ctl-bg-hover);border-color:
 *      var(--c-border-strong)".
 *
 * A SOURCE TEST, in the idiom of `report-print-axes.test.ts`: these are static class strings, a
 * hover is not reachable in jsdom, and what must not drift is the string.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const CANVAS = readFileSync(join(__dirname, "layout-grid-canvas.tsx"), "utf8");
const PALETTE = readFileSync(join(__dirname, "widget-palette.tsx"), "utf8");

/** The class list of the button whose aria-label comes from `key`. */
function buttonClass(source: string, key: string): string {
  const at = source.indexOf(key);
  expect(at, `${key} is gone — this test measures nothing`).toBeGreaterThan(-1);
  const open = source.lastIndexOf("<button", at);
  const className = source.indexOf('className="', open);
  expect(className).toBeGreaterThan(-1);
  expect(className).toBeLessThan(at);
  return source.slice(className + 11, source.indexOf('"', className + 11));
}

describe("the two block controls do not look the same under the hand", () => {
  const drag = buttonClass(CANVAS, "common.widgetDragAria");
  const remove = buttonClass(CANVAS, "common.widgetDeleteAria");

  it("gives the destructive one her warn ground, her danger ink and her danger edge", () => {
    expect(remove).toContain("hover:bg-warn-soft");
    expect(remove).toContain("hover:text-danger");
    expect(remove).toContain("hover:border-danger");
  });

  it("keeps the reversible one quiet — a raised edge and nothing else", () => {
    expect(drag).toContain("hover:border-border-strong");
    expect(drag).not.toContain("hover:bg-");
    expect(drag).not.toContain("hover:text-");
  });

  it("never lets the two hover to the same thing again", () => {
    const hovers = (cls: string) =>
      cls
        .split(/\s+/)
        .filter((c) => c.startsWith("hover:"))
        .sort();
    expect(hovers(drag)).not.toEqual(hovers(remove));
  });
});

describe("the palette tile", () => {
  it("raises its edge in the border token, not in a diluted ink", () => {
    expect(PALETTE).toContain("hover:border-border-strong");
    expect(PALETTE).not.toContain("hover:border-accent/35");
  });
});
