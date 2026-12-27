/**
 * EVERY HELP DRAWING FITS IN THE BOX IT DECLARES.
 *
 * WHY THIS EXISTS, and it is not hypothetical: `the-subtraction-behind-safe-to-spend` was written
 * with its result box at `x={-8}`, meant as a bleed and in fact eight pixels outside the viewBox.
 * An SVG clips silently — the box simply loses its left edge and rounded corner, on a page nobody
 * looks at twice. Nothing in this repository could have said so. `check_help_figures.py` checks
 * that a `:::figure` id resolves; `check_help_figure_review.py` pins the explanation to the
 * figure's definition version. Neither of them, and no gate outside this file, opens the drawing.
 *
 * WHAT IT ASSERTS, over every component in the registry rather than a list repeated here — a copy
 * of that list is a second definition, and the drawing that is added and forgotten is always the
 * one the copy misses:
 *
 *   · it renders an `<svg>` that declares a `viewBox`
 *   · every anchor a shape is placed at falls inside that viewBox
 *   · every rectangle ENDS inside it too, which is the half that catches a bleed
 *   · it has a `<title>` and a `<desc>`, both named by `aria-labelledby`
 *
 * WHAT IT CANNOT SEE, because jsdom does not lay text out: how WIDE a `<text>` renders. A label
 * anchored comfortably inside the frame can still run off the right-hand edge, and no assertion
 * here will say so. That remains a thing to look at. What this catches is the shape placed outside
 * the frame on purpose-by-accident, which is the mistake that is invisible rather than obvious.
 */
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { FIGURES } from "@/components/help/figures";

/** `"0 0 700 286"` → the four numbers, or null if the attribute is missing or malformed. */
const frameOf = (svg: SVGSVGElement) => {
  const parts = (svg.getAttribute("viewBox") ?? "").trim().split(/\s+/).map(Number);
  if (parts.length !== 4 || parts.some((n) => !Number.isFinite(n))) return null;
  const [minX, minY, width, height] = parts as [number, number, number, number];
  return { minX, minY, maxX: minX + width, maxY: minY + height };
};

const num = (el: Element, name: string) => {
  const raw = el.getAttribute(name);
  if (raw === null) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
};

describe("every help figure fits in the box it declares", () => {
  const ids = Object.keys(FIGURES).sort();

  it("has drawings to check, so the loop below is not vacuous", () => {
    expect(
      ids.length,
      "the registry is empty — this whole file would pass on nothing",
    ).toBeGreaterThan(5);
  });

  for (const id of ids) {
    describe(id, () => {
      const Figure = FIGURES[id]!;

      it("declares a viewBox and names itself for a screen reader", () => {
        const { container } = render(<Figure />);
        const svg = container.querySelector("svg");
        expect(svg, `${id} must render an <svg>`).not.toBeNull();
        expect(
          frameOf(svg as SVGSVGElement),
          `${id} must declare a parseable viewBox`,
        ).not.toBeNull();

        const labelledBy = (svg as SVGSVGElement).getAttribute("aria-labelledby");
        expect(labelledBy, `${id} must point at its own title and description`).toBeTruthy();
        for (const ref of (labelledBy ?? "").split(/\s+/)) {
          expect(
            container.querySelector(`#${ref}`),
            `${id}: aria-labelledby names "${ref}" and nothing in the drawing has that id`,
          ).not.toBeNull();
        }
        expect(
          container.querySelector("title")?.textContent?.trim(),
          `${id} needs a title`,
        ).toBeTruthy();
        expect(
          container.querySelector("desc")?.textContent?.trim(),
          `${id} needs a desc`,
        ).toBeTruthy();
      });

      it("places and ends every shape inside that box", () => {
        const { container } = render(<Figure />);
        const frame = frameOf(container.querySelector("svg") as SVGSVGElement)!;
        const outside: string[] = [];

        const check = (what: string, axis: "x" | "y", value: number) => {
          const lo = axis === "x" ? frame.minX : frame.minY;
          const hi = axis === "x" ? frame.maxX : frame.maxY;
          if (value < lo || value > hi) {
            outside.push(`${what} at ${axis}=${value}, outside ${lo}…${hi}`);
          }
        };

        container.querySelectorAll("rect").forEach((el, i) => {
          const x = num(el, "x") ?? 0;
          const y = num(el, "y") ?? 0;
          check(`rect ${i}`, "x", x);
          check(`rect ${i}`, "y", y);
          /* THE HALF THAT CATCHES A BLEED. A rectangle placed inside the frame can still reach
             past its far edge, and that is the same silent clip from the other side. */
          check(`rect ${i} right edge`, "x", x + (num(el, "width") ?? 0));
          check(`rect ${i} bottom edge`, "y", y + (num(el, "height") ?? 0));
        });
        container.querySelectorAll("line").forEach((el, i) => {
          check(`line ${i} start`, "x", num(el, "x1") ?? 0);
          check(`line ${i} start`, "y", num(el, "y1") ?? 0);
          check(`line ${i} end`, "x", num(el, "x2") ?? 0);
          check(`line ${i} end`, "y", num(el, "y2") ?? 0);
        });
        container.querySelectorAll("text").forEach((el, i) => {
          const x = num(el, "x");
          const y = num(el, "y");
          if (x !== null) check(`text ${i} ("${el.textContent?.slice(0, 24)}")`, "x", x);
          if (y !== null) check(`text ${i} ("${el.textContent?.slice(0, 24)}")`, "y", y);
        });
        container.querySelectorAll("circle").forEach((el, i) => {
          const cx = num(el, "cx") ?? 0;
          const cy = num(el, "cy") ?? 0;
          const r = num(el, "r") ?? 0;
          check(`circle ${i} left`, "x", cx - r);
          check(`circle ${i} right`, "x", cx + r);
          check(`circle ${i} top`, "y", cy - r);
          check(`circle ${i} bottom`, "y", cy + r);
        });

        expect(
          outside,
          `${id} draws outside its own viewBox, and SVG clips that silently — the shape simply\n` +
            `loses an edge on a page nobody looks at twice.`,
        ).toEqual([]);
      });
    });
  }
});
