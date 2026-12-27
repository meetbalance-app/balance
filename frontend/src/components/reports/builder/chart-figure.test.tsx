import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";

import { declarationsIn } from "../../../../scripts/check-paper-tokens.mjs";
import { ChartFigure } from "./chart-figure";

/**
 * R3b ON THE SHEET'S LEGEND: every category swatch carries the hairline.
 *
 * Her rule, in her words: "elke categoriestip krijgt inset 0 0 0 1px var(--hair). Dan is de vorm
 * in elk thema afgebakend, ongeacht de tint." Her drawing of the sheet (`sjablonen opgemaakt`)
 * draws it round the flat, the hatched and the stippled block alike, and the paper says why the
 * rule is not keyed on 3:1: against it (#fcfaf6) `--c4` flat stands at 1.48:1, and a textured
 * chip is mostly paper whatever tone it holds — `--c2`/hatch 2.31:1, `--c1`/stipple 1.99:1, at
 * the coverage `check-palette.mjs` measures with.
 *
 * The flat `<span>` branch of `ChartFigure` already carried the hairline as a box-shadow. The
 * textured branch is `CategorySwatch`, an SVG, and it carried nothing — so on her own
 * `Inkomsten vs uitgaven` the hatched expense chip stood on the paper with no edge. It cannot take
 * the hairline as a shadow: CSS paints an inset shadow beneath the element's content, the reason
 * one never shows on an `<img>`, so an opaque rect covers it. It is a 1px stroke on the rect
 * instead, and this test reads the rect.
 */
const PALE_SAND = "#d8cfbc"; // Papier --c4, the step that cannot hold its own edge (1.48:1)

const legend = [
  { key: "income", label: "Inkomsten", value: 1200 },
  { key: "expense", label: "Uitgaven", value: 800 },
  { key: "count", label: "Aantal", value: 12 },
];
const formatValue = (_key: string, value: number | null) => String(value ?? "-");

describe("ChartFigure legend swatches carry the R3b hairline", () => {
  it.each(["solid", "hatch", "stipple"] as const)(
    "gives every %s swatch a 1px stroke in the sheet's own hairline token",
    (texture) => {
      const { container } = render(
        <ChartFigure
          legend={legend}
          formatValue={formatValue}
          colorOf={() => PALE_SAND}
          textureOf={() => texture}
          texturePrefix="t"
        >
          <div />
        </ChartFigure>,
      );
      // The swatch's own rect is the DIRECT child of its svg — a bare `rect` would also match
      // the one inside a pattern definition, which carries no stroke and never should.
      const rects = Array.from(container.querySelectorAll("figcaption svg > rect"));
      expect(rects).toHaveLength(legend.length);
      for (const rect of rects) {
        expect(rect.getAttribute("stroke")).toBe("var(--hair)");
        expect(rect.getAttribute("stroke-width")).toBe("1");
      }
    },
  );

  it("keeps the flat branch on the same hairline, so one page carries one edge", () => {
    const { container } = render(
      <ChartFigure legend={legend} formatValue={formatValue} colorOf={() => PALE_SAND}>
        <div />
      </ChartFigure>,
    );
    const spans = Array.from(container.querySelectorAll("figcaption span[aria-hidden]"));
    expect(spans).toHaveLength(legend.length);
    for (const span of spans) {
      expect(span.className).toContain("shadow-[inset_0_0_0_1px_var(--hair)]");
    }
  });
});

describe("the sheet's hairline is the paper's in both themes (P1)", () => {
  /* `--hair` is an rgba, so `check-paper-tokens.mjs` — which reads `r g b` triples — cannot see
     it, and a token the sheet does not pin resolves to the dark theme's value on a dark screen:
     a pale line on a light sheet. Read on the source, because jsdom resolves no custom property. */
  const css = readFileSync(join(__dirname, "../../../app/globals.css"), "utf8");

  it("pins --hair on .report-paper to the light value", () => {
    const light = declarationsIn(css, "  :root {")?.get("--hair");
    expect(light).toBe("rgba(36, 30, 22, 0.14)");
    expect(declarationsIn(css, "  .report-paper,")?.get("--hair")).toBe(light);
  });
});
