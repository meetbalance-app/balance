import type { CSSProperties } from "react";

import type { CategoryTexture } from "@/lib/colors";

/**
 * A fill plus its texture, as CSS a headless Chromium prints — the printed money flow's swatch.
 *
 * The pattern is drawn in transparent black rather than in a second tone, so it darkens the step
 * it sits on without moving it to another rung — the ladder stays a ladder and the texture is the
 * second channel, which is the whole point of having one.
 *
 * HER THREE ALPHAS (her answer A3 of 25 September 2026, #789, her register row L45-32): the -45°
 * hatch 0.26, the dot 0.30, the vertical hatch 0.26. The dot gets more because it covers less of
 * the surface. They were 0.20 / 0.24 / 0.20, under the 0.26 to 0.30 her drawing gives. The sheet
 * is paper in both themes, so the ink is plain black at an alpha and the same in both. No token,
 * by her ruling: one sheet, one place. A texture drawn anywhere else is the day it becomes one,
 * which is why the numbers live here and not in the document that prints them.
 */
export function paperFlowFill(ink: {
  fill: string;
  texture: CategoryTexture | "vertical";
}): CSSProperties {
  switch (ink.texture) {
    case "hatch":
      return {
        backgroundColor: ink.fill,
        backgroundImage:
          "repeating-linear-gradient(-45deg, rgb(0 0 0 / 0.26) 0 1.5px, transparent 1.5px 5px)",
      };
    case "stipple":
      return {
        backgroundColor: ink.fill,
        backgroundImage: "radial-gradient(rgb(0 0 0 / 0.30) 0.9px, transparent 1px)",
        backgroundSize: "5px 5px",
      };
    case "vertical":
      return {
        backgroundColor: ink.fill,
        backgroundImage:
          "repeating-linear-gradient(90deg, rgb(0 0 0 / 0.26) 0 1.5px, transparent 1.5px 5px)",
      };
    default:
      return { backgroundColor: ink.fill };
  }
}
