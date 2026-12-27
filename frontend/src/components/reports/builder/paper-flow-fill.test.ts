import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { paperFlowFill } from "./paper-flow-fill";

/**
 * HER A3 OF 25 SEPTEMBER 2026 — the texture on the report sheet, "drie getallen, geen token"
 * (#789, her register row L45-32). The numbers are exact on purpose: a bound would pass on the
 * 0.20 / 0.24 / 0.20 this replaced.
 */
const FILL = "rgb(var(--h2))";
const TEXTURED = ["hatch", "stipple", "vertical"] as const;

const image = (texture: (typeof TEXTURED)[number]) =>
  String(paperFlowFill({ fill: FILL, texture }).backgroundImage);

/** The black ink's alpha, read out of the gradient the sheet prints. */
const alpha = (texture: (typeof TEXTURED)[number]) =>
  /rgb\(0 0 0 \/ ([0-9.]+)\)/.exec(image(texture))?.[1];

describe("the texture on the report sheet", () => {
  it("prints the -45° hatch at 0.26, the dot at 0.30 and the vertical hatch at 0.26", () => {
    expect(alpha("hatch")).toBe("0.26");
    expect(alpha("stipple")).toBe("0.30");
    expect(alpha("vertical")).toBe("0.26");
  });

  it("keeps each number on its own pattern", () => {
    // The two hatches share 0.26, so a swap of their patterns would pass the case above.
    expect(image("hatch")).toMatch(/^repeating-linear-gradient\(-45deg, /);
    expect(image("vertical")).toMatch(/^repeating-linear-gradient\(90deg, /);
    expect(image("stipple")).toMatch(/^radial-gradient\(/);
    expect(paperFlowFill({ fill: FILL, texture: "stipple" }).backgroundSize).toBe("5px 5px");
  });

  it("is the same in both themes: black at an alpha over the step, never a token", () => {
    for (const texture of TEXTURED) {
      expect(image(texture)).not.toContain("var(");
      expect(paperFlowFill({ fill: FILL, texture }).backgroundColor).toBe(FILL);
    }
  });

  it("leaves a solid step flat", () => {
    expect(paperFlowFill({ fill: FILL, texture: "solid" })).toEqual({ backgroundColor: FILL });
  });

  it("is the one place the sheet keeps them", () => {
    // Her "geen token: het is één vel, één plek". The printed document draws its swatch through
    // this helper; a second copy of the ink there is the moment the numbers need a token.
    const printed = readFileSync(
      join(process.cwd(), "src/components/reports/builder/report-print-document.tsx"),
      "utf8",
    );
    expect(printed).toContain('import { paperFlowFill } from "./paper-flow-fill";');
    expect(printed).not.toContain("rgb(0 0 0 /");
  });
});
