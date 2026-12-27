import type { ReactNode } from "react";

import { renderWithI18n as render } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { CashflowPoint, NetWorthEntry, NetWorthHistoryPoint } from "@/lib/types";

import { NetWorthTrend } from "./net-worth-trend";

/**
 * THE READER IS TOLD WHY THE SPLIT IS NOT THERE — the wiring half of `netWorthSpan`.
 *
 * `net-worth-breakdown.test.ts` proves the arithmetic withholds. That is not the same claim as
 * "this card fetches the entries and says so", which is the shape the card work already had to
 * learn once: inheriting from a tested function is an argument, not a measurement. What is pinned
 * here is that the component asks for the entries over ITS OWN window and renders the sentence
 * instead of a bare pair of dashes.
 */

vi.mock("recharts", async () => {
  const React = await import("react");
  const passthrough = (name: string) => {
    const Comp = ({ children }: { children?: ReactNode }) =>
      React.createElement("div", { "data-chart": name }, children);
    Comp.displayName = name;
    return Comp;
  };
  return {
    AreaChart: passthrough("AreaChart"),
    Area: passthrough("Area"),
    Line: passthrough("Line"),
    XAxis: passthrough("XAxis"),
    YAxis: passthrough("YAxis"),
    Tooltip: passthrough("Tooltip"),
    ResponsiveContainer: passthrough("ResponsiveContainer"),
    ReferenceLine: passthrough("ReferenceLine"),
  };
});

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/hooks/use-api", () => ({
  useNetWorthHistory: vi.fn(),
  useCashflow: vi.fn(),
  useMilestones: vi.fn(),
  // Read for the repayable-debt caveat (#550). Empty here, so the clause stays silent and
  // these assertions keep measuring the split they were written for; `mortgage-caveat.test.tsx`
  // is where the condition itself is taken apart.
  useManualAssets: vi.fn(),
  useNetWorthEntries: vi.fn(),
  useTriggerSync: vi.fn(),
}));

const point = (date: string, balance: number): NetWorthHistoryPoint => ({
  base_currency: "EUR",
  date,
  balance,
});

const month = (m: string, net: number): CashflowPoint =>
  ({ month: m, income: net, expenses: 0, net }) as CashflowPoint;

/** Twelve whole months back from a fixed "today", so the window is not clock-dependent. */
const TODAY = new Date();
const monthsBack = (n: number) => {
  const d = new Date(Date.UTC(TODAY.getFullYear(), TODAY.getMonth() - n, 1));
  return d.toISOString().slice(0, 10);
};
const monthKey = (n: number) => monthsBack(n).slice(0, 7);

const FLOW = Array.from({ length: 12 }, (_, i) => month(monthKey(11 - i), 100));

function arrange(opts: { history: NetWorthHistoryPoint[]; entries: NetWorthEntry[] }) {
  vi.mocked(useApi.useNetWorthHistory).mockReturnValue({
    data: opts.history,
    isLoading: false,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: Date.now(),
  } as unknown as ReturnType<typeof useApi.useNetWorthHistory>);
  vi.mocked(useApi.useCashflow).mockReturnValue({
    data: FLOW,
  } as unknown as ReturnType<typeof useApi.useCashflow>);
  vi.mocked(useApi.useManualAssets).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useManualAssets>);
  vi.mocked(useApi.useNetWorthEntries).mockReturnValue({
    data: opts.entries,
  } as unknown as ReturnType<typeof useApi.useNetWorthEntries>);
  vi.mocked(useApi.useMilestones).mockReturnValue({
    data: [],
  } as unknown as ReturnType<typeof useApi.useMilestones>);
  vi.mocked(useApi.useTriggerSync).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useTriggerSync>);
}

describe("NetWorthTrend — the split and its conditions", () => {
  beforeEach(() => vi.clearAllMocks());

  /* THE SPLIT ITSELF IS NO LONGER DRAWN HERE (6 September 2026). The drawer was cleared down to
     its chart: it held three rows, a reading sentence, a caveat and a milestone list on top of the
     graph, and the maintainer's verdict was that this is far too much for one drawer. The figure
     explains itself where it stands now, so the split under the chart had become the third place
     saying the same thing.
     What stayed is the half these three remaining tests are about — the line that says WHY the
     split is unavailable, which was never the noise. The assertion that used to live here read
     `getAllByText(/1,800/)` against a row this drawer no longer has. */

  it("asks for the entries over the same window it draws", () => {
    arrange({
      history: [point(monthsBack(11), 10_000), point(monthsBack(0), 13_000)],
      entries: [],
    });
    render(<NetWorthTrend />);
    const historyCall = vi.mocked(useApi.useNetWorthHistory).mock.calls[0]?.[0];
    const entriesCall = vi.mocked(useApi.useNetWorthEntries).mock.calls[0]?.[0];
    expect(entriesCall?.from_date).toBe(historyCall?.from_date);
  });

  /* THE TWO WITHHELD-REASON TESTS WENT WITH THE SENTENCES THEY PINNED. Those sentences explained
     why the three-way split was unavailable, and the split is no longer drawn here at all — with
     no row missing there is nothing to explain. Where a figure IS withheld the reason now sits in
     the figure's own panel, beside the trace that declares it.
     The test above stays: the window the drawer ASKS for must still match the one it draws, which
     is a property of the chart and not of the block that was removed. */
});
