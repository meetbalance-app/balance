"use client";

import { useTheme } from "next-themes";
import { useMemo } from "react";
import { resolveChartColors, type ChartColors } from "@/lib/colors";

/**
 * Theme-aware chart colours. Returns the same shapes as the static `lib/colors`
 * exports (`C`, `getCategoryColor`, `CHART_PALETTE`, …) but resolved for the ACTIVE
 * theme — so dark-mode charts render in the Cognac Noir warm-amber family instead of
 * the cold Linnen hexes. Re-renders (and recolours) when the user toggles the theme.
 *
 * SVG/Recharts fills can't follow CSS variables reliably, so chart components read
 * their raw colours from here. Before mount `resolvedTheme` is undefined → light
 * (matches SSR + the report/PDF surface, which renders light).
 */
export function useChartColors(): ChartColors {
  const { resolvedTheme } = useTheme();
  const isDark = resolvedTheme === "dark";
  return useMemo(() => resolveChartColors(isDark), [isDark]);
}
