/**
 * The amount tick inside a real recharts chart (#2128): the axis's ticks reach every label through
 * the chart's own store, so an axis of 0 · 1,5M · 3M reads "1.5M · 3.0M" once it is drawn.
 */
import { render, waitFor } from "@testing-library/react";
import { Line, LineChart, XAxis, YAxis } from "recharts";
import { describe, expect, it } from "vitest";

import { formatAxisLabel } from "@/lib/utils";
import { AxisAmountTick } from "./axis-amount-tick";

function labels(container: HTMLElement): string[] {
  return Array.from(
    container.querySelectorAll(".recharts-yAxis-tick-labels .recharts-cartesian-axis-tick-value"),
    (tick) => tick.textContent ?? "",
  );
}

describe("an amount axis in a drawn chart", () => {
  it("gives every tick the decimals of the axis", async () => {
    const data = [
      { month: "Jan", value: 1_000_000 },
      { month: "Feb", value: 2_900_000 },
    ];
    const { container } = render(
      <LineChart width={400} height={240} data={data}>
        <XAxis dataKey="month" />
        <YAxis
          domain={[0, "auto"]}
          tickCount={3}
          width={48}
          tick={<AxisAmountTick axis="y" />}
          tickFormatter={(value: number) => formatAxisLabel(Number(value))}
        />
        <Line dataKey="value" isAnimationActive={false} />
      </LineChart>,
    );
    await waitFor(() => expect(labels(container)).toEqual(["0", "1.5M", "3.0M"]));
  });
});
