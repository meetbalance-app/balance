/**
 * The paper floor gate, tested on its own terms.
 *
 * A gate that only ever runs against the real tree is a gate whose failure path nobody has seen.
 * Each case here hands the pure functions a fixture and asserts what they find — including the
 * four ways a size reaches the sheet and the one way a region can go missing.
 */
import { describe, expect, it } from "vitest";

import {
  PAPER_FLOOR,
  classSizesFromCss,
  classSizesFromTailwind,
  findings,
  regionOf,
  sizesIn,
} from "./check-paper-min-size.mjs";

describe("where a named size comes from", () => {
  it("reads the utility classes out of the stylesheet rather than repeating them", () => {
    const css = `
      .label-group {
        font-size: 9px;
        font-weight: 600;
      }
      .label-micro {
        font-size: 10.5px;
      }
      .not-a-size {
        color: red;
      }
    `;
    const sizes = classSizesFromCss(css);
    expect(sizes.get("label-group")).toBe(9);
    expect(sizes.get("label-micro")).toBe(10.5);
    expect(sizes.has("not-a-size")).toBe(false);
  });

  it("reads the Tailwind scale, so `text-xs` is this app's 11.5 and not Tailwind's 12", () => {
    const config = `
    theme: {
      fontSize: {
        xs: ["11.5px", { lineHeight: "16px" }],
        sm: ["13px", { lineHeight: "18px" }],
        caption: ["11.5px", { lineHeight: "16px", letterSpacing: "0.01em" }],
      },
      borderRadius: {
        input: "10px",
      },
`;
    const sizes = classSizesFromTailwind(config);
    expect(sizes.get("text-xs")).toBe(11.5);
    expect(sizes.get("text-sm")).toBe(13);
    expect(sizes.get("text-caption")).toBe(11.5);
    expect(sizes.has("text-input")).toBe(false);
  });
});

describe("the four ways a size reaches the sheet", () => {
  const classSizes = new Map([
    ["label-group", 9],
    ["label-micro", 10.5],
  ]);

  it("finds an arbitrary utility, a chart tick and a named class", () => {
    const text = `
      <p className="label-group">Rapport</p>
      <span className="text-[9.5px]">bron</span>
      <XAxis tick={{ fontSize: 10 }} />
    `;
    /* A numeric comparator, not a bare `sort()` — that one compares as strings and puts 10 first. */
    const sizes = sizesIn(text, classSizes).map((hit) => hit.px);
    expect(sizes.sort((a, b) => a - b)).toEqual([9, 9.5, 10]);
  });

  it("finds the JSX prop form, which is how a LabelList takes its size", () => {
    /* READERS' D1: the bar-chart value labels stood at `fontSize={10}` under a green run, because
       only the tick-object form `fontSize: 10` was read. Both reach the same `<text>` on paper. */
    const hits = sizesIn('<LabelList position="top" fontSize={10} />', classSizes);
    expect(hits).toEqual([{ px: 10, how: "fontSize={10}" }]);
  });

  it("does not match a class that is only a prefix of the one it looks for", () => {
    /* `label-group` must not fire on `label-grouped`, or the gate reports a size that is not set. */
    const sizes = sizesIn('<p className="label-grouped">x</p>', classSizes);
    expect(sizes).toEqual([]);
  });
});

describe("a file that draws both a sheet and a screen", () => {
  const source = [
    "function ReportHead() {",
    '  return <p className="text-[9px]">kicker</p>;',
    "}",
    "",
    "function PageChips() {",
    '  return <button className="text-[9px]">1</button>;',
    "}",
    "",
  ].join("\n");

  it("takes only the named paper region, so the chrome keeps its 9px", () => {
    const hits = findings([["canvas.tsx", source]], new Map(), {
      "canvas.tsx": ["ReportHead"],
    });
    expect(hits).toHaveLength(1);
    expect(hits[0].region).toBe("ReportHead");
    expect(hits[0].px).toBe(9);
  });

  it("reads the whole file when the region list is null", () => {
    const hits = findings([["print.tsx", source]], new Map(), { "print.tsx": null });
    expect(hits).toHaveLength(2);
  });

  it("says so when a named region is gone, instead of passing on an empty search", () => {
    /* THE FAILURE THIS EXISTS FOR: rename `PaperFooter` and a region-keyed gate finds nothing in
       it, forever, and reports OK. Absence has to be louder than emptiness. */
    const hits = findings([["canvas.tsx", source]], new Map(), {
      "canvas.tsx": ["PaperFooter"],
    });
    expect(hits).toHaveLength(1);
    expect(hits[0].how).toContain("REGION NOT FOUND");
  });

  it("ends a region at the next top-level declaration, not at the end of the file", () => {
    const region = regionOf(source, "ReportHead");
    expect(region).toContain("kicker");
    expect(region).not.toContain("PageChips");
  });
});

describe("the floor itself", () => {
  it("is 10.5px — 8pt at 96dpi, her §27.2", () => {
    expect(PAPER_FLOOR).toBe(10.5);
  });

  it("passes a size that sits exactly on it", () => {
    const hits = findings([["print.tsx", '<p className="text-[10.5px]">x</p>']], new Map(), {
      "print.tsx": null,
    });
    expect(hits).toEqual([]);
  });
});
