import { describe, expect, it } from "vitest";

import {
  DEFERRED,
  PAINTED,
  RETIRED,
  rawStrokesIn,
  retiredWeightsIn,
} from "./check-icon-stroke.mjs";

describe("the icon stroke", () => {
  const lucide = 'import { Shield, Check } from "lucide-react";\n';

  it("catches a lucide shape carrying the painted number raw", () => {
    /* The defect is invisible by reading: the number in the JSX equals the number in the spec, and
       the icon still paints a third too light because lucide draws on 24 units. */
    const found = rawStrokesIn(`${lucide}<Shield size={13} strokeWidth={1.3} />`, "src/x.tsx");
    expect(found.map((f) => f.icon)).toEqual(["Shield"]);
  });

  it("leaves a wrapped one alone", () => {
    expect(rawStrokesIn(`${lucide}<Shield strokeWidth={stroke16(1.3)} />`, "src/x.tsx")).toEqual(
      [],
    );
  });

  it("leaves a shape drawn on viewBox 16 alone, because the raw number is already painted", () => {
    /* The mirror of the bug. Running `stroke16()` over a 16-grid shape paints it half again too
       thick, so the `Row*` set must NOT be wrapped — and this gate must not ask for it. */
    const own = 'import { RowBook } from "@/components/ui/row-icons";\n';
    expect(rawStrokesIn(`${own}<RowBook size={16} strokeWidth={1.3} />`, "src/x.tsx")).toEqual([]);
  });

  it("leaves every OTHER bare number alone, or it would report 79 good sites", () => {
    /* Measured before this was narrowed: 79 lucide shapes carry a bare number, and almost all are
       a weight chosen for that icon at that size rather than a missed wrap of her 1.30. A gate
       that reports those is a gate somebody switches off. 1.4 is not in this list any more — it
       has its own rule since 9 September, and `retiredWeightsIn` is what reports it. */
    expect(rawStrokesIn(`${lucide}<Check strokeWidth={2.2} />`, "src/x.tsx")).toEqual([]);
    expect(rawStrokesIn(`${lucide}<Check strokeWidth={1.8} />`, "src/x.tsx")).toEqual([]);
    expect(PAINTED).toBe(1.3);
  });

  it("treats a component typed LucideIcon as lucide, whatever the caller named it", () => {
    const src =
      "interface P { icon: LucideIcon }\nconst X = ({ icon: Icon }) => <Icon strokeWidth={1.3} />;";
    expect(rawStrokesIn(src, "src/x.tsx").map((f) => f.icon)).toEqual(["Icon"]);
  });

  it("carries only sites that cannot be repaired from here", () => {
    expect(DEFERRED.every((d) => d.why && d.count > 0)).toBe(true);
  });

  describe("the retired weight", () => {
    /* Her ruling of 9 September 2026: 1.4 is not a second thickness, it is a second number. It had
       reached 33 sites while the gate carried it as an open question, which is why the answer is
       gated rather than written down. */
    it("catches the wrapped form wherever it appears", () => {
      const found = retiredWeightsIn(`${lucide}<Check strokeWidth={stroke16(1.4)} />`, "src/x.tsx");
      expect(found.map((f) => f.form)).toEqual(["wrapped"]);
      expect(RETIRED).toBe(1.4);
    });

    it("catches it inside a comment, which is where a swept number survives", () => {
      /* The arithmetic quoted beside a stroke is part of that stroke: `category-workbench.tsx`
         carried `13/24 x stroke16(1.4) = 1.1375px` in the close button's own comment, and a sweep
         of the JSX alone would have left the old answer standing next to the new stroke. */
      expect(retiredWeightsIn("/* 13/24 x stroke16(1.4) = 1.1375px */", "src/x.tsx")).toHaveLength(
        1,
      );
    });

    it("catches a bare 1.4 on a lucide shape", () => {
      const found = retiredWeightsIn(`${lucide}<Check strokeWidth={1.4} />`, "src/x.tsx");
      expect(found.map((f) => [f.icon, f.form])).toEqual([["Check", "bare"]]);
    });

    it("leaves the wrapped weights she did NOT retire alone", () => {
      /* Measured: `stroke16` also carries 1.5, 1.6, 1.7, 1.8 and 2 in this tree. Her reason —
         seven per cent is a rounding difference in the paint — does not reach 1.6 (23% heavier)
         or 1.8 (38%). A rule that generalises past its reason is a rule nobody can predict. */
      for (const weight of [1.3, 1.5, 1.6, 1.7, 1.8, 2]) {
        expect(
          retiredWeightsIn(`${lucide}<Check strokeWidth={stroke16(${weight})} />`, "src/x.tsx"),
        ).toEqual([]);
      }
    });

    it("leaves a chart primitive alone, because a drawn line sits on no grid", () => {
      const recharts = 'import { Line } from "recharts";\n';
      expect(retiredWeightsIn(`${recharts}<Line strokeWidth={1.4} />`, "src/x.tsx")).toEqual([]);
    });
  });
  it("reads a tag to its closing bracket, not to the end of its first line", () => {
    /* FOUND BY FALSIFYING. Reverting a repair in the tree produced a GREEN run, because the
       element it reverted was written across several lines — which most icons are, carrying a
       size, a stroke and a className. A single-line regex protects only the tidy half of a tree. */
    const multiline = [
      'import { Heart } from "lucide-react";',
      "<Heart",
      "  size={11}",
      "  strokeWidth={1.3}",
      '  className="flex-shrink-0"',
      "/>",
    ].join("\n");
    expect(rawStrokesIn(multiline, "src/x.tsx").map((f) => f.icon)).toEqual(["Heart"]);
  });
});
