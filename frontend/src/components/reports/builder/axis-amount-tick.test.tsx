/**
 * One number of decimals per amount axis on the report's charts (#2128, her A12 of 5 October 2026).
 *
 * recharts formats a tick alone, so `AxisAmountTick` reads the axis's other ticks from the chart.
 * The chart's store is replaced here by what it would hold once the axis is drawn.
 */
import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const drawn = vi.hoisted(() => ({
  x: undefined as { value: number }[] | undefined,
  y: undefined as { value: number }[] | undefined,
}));

vi.mock("recharts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("recharts")>()),
  useXAxisTicks: () => drawn.x,
  useYAxisTicks: () => drawn.y,
}));

import { AxisAmountTick } from "./axis-amount-tick";

const ticks = (...values: number[]) => values.map((value) => ({ value }));

function label(axis: "x" | "y", value: number): string {
  const { container, unmount } = render(
    <svg>
      <AxisAmountTick axis={axis} x={0} y={0} payload={{ value }} />
    </svg>,
  );
  const text = container.querySelector("text")?.textContent ?? "";
  unmount();
  return text;
}

describe("a tick on a report's amount axis", () => {
  it("gives every tick one decimal when one of the axis's ticks falls on a half", () => {
    drawn.y = ticks(0, 1_500_000, 3_000_000);
    expect(label("y", 3_000_000)).toBe("3.0M");
    expect(label("y", 1_500_000)).toBe("1.5M");
  });

  it("gives none when every tick is round, and reads its own axis", () => {
    drawn.y = ticks(0, 2_000_000, 4_000_000);
    drawn.x = ticks(0, 12_500, 25_000);
    expect(label("y", 4_000_000)).toBe("4M");
    expect(label("x", 25_000)).toBe("25.0K");
  });

  it("decides for itself before the axis is drawn, and never prints a bare ,0K", () => {
    drawn.y = undefined;
    expect(label("y", 3_000_000)).toBe("3M");
  });
});
