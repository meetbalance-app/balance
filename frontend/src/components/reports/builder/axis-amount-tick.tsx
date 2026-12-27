"use client";

import { Text, useXAxisTicks, useYAxisTicks, type TextProps } from "recharts";
import { formatAxisLabel } from "@/lib/utils";

/**
 * A TICK ON AN AMOUNT AXIS, with one number of decimals for the whole axis — her A12 of 5 October
 * 2026: all ticks round, none ("10K, 20K"); one on a half, all with one ("1,5M, 3,0M").
 *
 * recharts hands a `tickFormatter` one value at a time, so the axis's other ticks are read from the
 * chart itself, once it has drawn them; until then each tick decides for itself, which is never a
 * ",0K" either. Drawn as recharts draws a tick (`Text` with the props it hands every tick element),
 * so only the words change.
 */
export function AxisAmountTick({
  axis,
  payload,
  ...props
}: TextProps & { axis: "x" | "y"; payload?: { value?: unknown } }) {
  const xTicks = useXAxisTicks();
  const yTicks = useYAxisTicks();
  const ticks = (axis === "x" ? xTicks : yTicks)?.map((tick) => Number(tick.value)) ?? [];
  return <Text {...props}>{formatAxisLabel(Number(payload?.value), ticks)}</Text>;
}
