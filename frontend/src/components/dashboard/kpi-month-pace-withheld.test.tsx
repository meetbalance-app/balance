/**
 * A closed month whose change was withheld is judged against nothing (#1954).
 *
 * Under a closed month the Vermogen card states her yardstick: was this month above or below the
 * average month of the year before. The card handed the month's change as `delta ?? 0`, so a month
 * whose change no rate could measure was still called above or below the average, beside the dash
 * the change itself printed. A comparison needs both ends, the month's own included (#1581).
 */
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const served = vi.hoisted(() => ({
  summary: undefined as Record<string, unknown> | undefined,
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(""),
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

/** Five month closes before March 2025: four changes of 1,000 each, an average month of 1,000. */
const HISTORY = [
  { date: "2024-10-31", balance: 100_000 },
  { date: "2024-11-30", balance: 101_000 },
  { date: "2024-12-31", balance: 102_000 },
  { date: "2025-01-31", balance: 103_000 },
  { date: "2025-02-28", balance: 104_000 },
];

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    isPending: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useAccounts: () => ({ data: [{ id: "acc", is_active: true }], isLoading: false }),
    useDashboardSummary: () => ({
      data: served.summary,
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 0,
    }),
    useNetWorthHistory: () => ({
      data: HISTORY,
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 0,
    }),
  };
});

import { renderWithI18n } from "@/test/render";
import { KpiHero } from "@/components/dashboard/kpi-hero";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const MARCH = { from_date: "2025-03-01", to_date: "2025-03-31" };
const mount = () =>
  renderWithI18n(<KpiHero period={MARCH} periodLabel="March 2025" slot="networth" />);

beforeEach(() => {
  served.summary = undefined;
});

describe("the yardstick under a closed month (#1954)", () => {
  it("judges a measured month against the average month", () => {
    // THE INSTRUMENT: with the change measured the sentence is there, so its absence below means
    // something.
    served.summary = { net_worth: 106_500, net_worth_delta_month: 2_500, net_worth_trace: null };
    expect(mount().container.textContent).toContain("above your average month of");
  });

  it("judges nothing when the month's change was withheld", () => {
    served.summary = { net_worth: 106_500, net_worth_delta_month: null, net_worth_trace: null };
    const text = mount().container.textContent ?? "";
    expect(text).not.toContain("above your average month of");
    expect(text).not.toContain("below your average month of");
  });
});
