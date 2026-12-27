/**
 * The calculated stretch of the net-worth line is dotted (#1559, her answer 1b of 26 September
 * 2026). Before the first stored snapshot the drawer's points are calculated, not measured; the
 * line over them is dotted in the measured line's own colour and width and turns solid on the
 * first measured point, while the fill under the whole series stays as it was.
 *
 * recharts is replaced by parts that print the props they were handed, so the test reads what the
 * chart was told to draw rather than what jsdom can lay out (it lays out nothing).
 */
import type { ReactNode } from "react";

import { renderWithI18n as render } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { NetWorthHistoryPoint } from "@/lib/types";

import { NetWorthTrend } from "./net-worth-trend";

vi.mock("recharts", async () => {
  const React = await import("react");
  type Props = {
    children?: ReactNode;
    data?: unknown[];
    dataKey?: string;
    stroke?: string;
    strokeWidth?: number;
    strokeDasharray?: string;
    fill?: string;
  };
  const part = (name: string) => {
    const Comp = ({ children, data, ...props }: Props) =>
      React.createElement(
        "div",
        {
          "data-chart": name,
          "data-key": props.dataKey,
          "data-stroke": props.stroke,
          "data-width": props.strokeWidth,
          "data-dash": props.strokeDasharray,
          "data-fill": props.fill,
          "data-rows": data ? JSON.stringify(data) : undefined,
        },
        children,
      );
    Comp.displayName = name;
    return Comp;
  };
  return {
    AreaChart: part("AreaChart"),
    Area: part("Area"),
    Line: part("Line"),
    XAxis: part("XAxis"),
    YAxis: part("YAxis"),
    Tooltip: part("Tooltip"),
    ResponsiveContainer: part("ResponsiveContainer"),
    ReferenceLine: part("ReferenceLine"),
  };
});

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/hooks/use-api", () => ({
  useNetWorthHistory: vi.fn(),
  useCashflow: vi.fn(),
  useMilestones: vi.fn(),
  useManualAssets: vi.fn(),
  useNetWorthEntries: vi.fn(),
  useTriggerSync: vi.fn(),
}));

const point = (date: string, balance: number, computed: boolean): NetWorthHistoryPoint => ({
  base_currency: "EUR",
  date,
  balance,
  computed,
});

function arrange(history: NetWorthHistoryPoint[]) {
  vi.mocked(useApi.useNetWorthHistory).mockReturnValue({
    data: history,
    isLoading: false,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: Date.now(),
  } as unknown as ReturnType<typeof useApi.useNetWorthHistory>);
  vi.mocked(useApi.useCashflow).mockReturnValue({
    data: [],
  } as unknown as ReturnType<typeof useApi.useCashflow>);
  vi.mocked(useApi.useManualAssets).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useManualAssets>);
  vi.mocked(useApi.useNetWorthEntries).mockReturnValue({
    data: [],
  } as unknown as ReturnType<typeof useApi.useNetWorthEntries>);
  vi.mocked(useApi.useMilestones).mockReturnValue({
    data: [],
  } as unknown as ReturnType<typeof useApi.useMilestones>);
  vi.mocked(useApi.useTriggerSync).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useTriggerSync>);
}

type Row = { date: string; calculatedLine?: number; measuredLine?: number };

/** What the chart was handed: the fill, the two halves of the line, and the rows under them. */
function chart(container: HTMLElement) {
  const part = (name: string) => container.querySelector(`[data-chart="${name}"]`);
  const lines = Array.from(container.querySelectorAll('[data-chart="Line"]'));
  return {
    area: part("Area")!,
    dotted: lines.find((line) => line.getAttribute("data-key") === "calculatedLine")!,
    solid: lines.find((line) => line.getAttribute("data-key") === "measuredLine")!,
    rows: JSON.parse(part("AreaChart")?.getAttribute("data-rows") ?? "[]") as Row[],
  };
}

describe("NetWorthTrend — the calculated stretch (#1559, her answer 1b)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("dots the calculated months and draws solid from the first measured point", () => {
    arrange([
      point("2025-10-31", 1_000, true),
      point("2025-11-30", 1_100, true),
      point("2025-12-31", 1_200, false),
      point("2026-01-31", 1_300, false),
    ]);
    const { area, dotted, solid, rows } = chart(render(<NetWorthTrend />).container);

    // The fill keeps the whole series and draws no line of its own.
    expect(area.getAttribute("data-key")).toBe("primaryValue");
    expect(area.getAttribute("data-stroke")).toBe("none");
    // One ink and one width for both halves; only the calculated half is dotted.
    const ink = area.getAttribute("data-fill");
    expect(ink).toBeTruthy();
    expect(dotted.getAttribute("data-stroke")).toBe(ink);
    expect(solid.getAttribute("data-stroke")).toBe(ink);
    expect(dotted.getAttribute("data-width")).toBe(solid.getAttribute("data-width"));
    expect(dotted.getAttribute("data-dash")).toBeTruthy();
    expect(solid.hasAttribute("data-dash")).toBe(false);

    // Dotted up to the first measured point, solid from it: the two meet on 31 December.
    expect(rows.map((r) => [r.date, r.calculatedLine ?? null, r.measuredLine ?? null])).toEqual([
      ["2025-10-31", 1_000, null],
      ["2025-11-30", 1_100, null],
      ["2025-12-31", 1_200, 1_200],
      ["2026-01-31", null, 1_300],
    ]);
  });

  it("draws a measured series solid throughout", () => {
    arrange([
      point("2025-10-31", 1_000, false),
      point("2025-11-30", 1_100, false),
      point("2025-12-31", 1_200, false),
    ]);
    const { rows } = chart(render(<NetWorthTrend />).container);
    expect(rows).toHaveLength(3);
    expect(rows.every((r) => r.calculatedLine === undefined)).toBe(true);
    expect(rows.map((r) => r.measuredLine)).toEqual([1_000, 1_100, 1_200]);
  });
});
