/**
 * The eye on the Income figure names a booking left out of the totals on its own, wherever it
 * names an excluded category (her answer of 24 September): two lines, each only when its count is
 * above zero, and the eye appears for single bookings alone too.
 */
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  leftOut: 0,
  excludedCategories: 0,
  excludedSpending: 0,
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
    useCategoryName: () => (_id: string, name: string) => name,
    useDashboardSummary: () => ({
      data: {
        total_income_month: 3100,
        total_expenses_month: 2400,
        left_out_bookings: state.leftOut,
      },
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 0,
    }),
    useCategories: () => ({
      data: [
        ...Array.from({ length: state.excludedCategories }, (_, i) => ({
          id: `cat_out_${i}`,
          name: `Out ${i}`,
          color: null,
          icon: null,
          monthly_budget: 0,
          is_system: false,
          is_excluded_from_cashflow: true,
          kind: "income",
        })),
        ...Array.from({ length: state.excludedSpending }, (_, i) => ({
          id: `cat_spend_out_${i}`,
          name: `Spend out ${i}`,
          color: null,
          icon: null,
          monthly_budget: 0,
          is_system: false,
          is_excluded_from_cashflow: true,
          kind: "expense",
        })),
      ],
    }),
  };
});

import { fireEvent, renderWithI18n, screen } from "@/test/render";
import { KpiHero } from "@/components/dashboard/kpi-hero";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({ "/api/v1/dashboard/financial-health": NO_ANSWER, "/api/v1/region": NO_ANSWER }),
);

const PERIOD = { from_date: "2026-03-01", to_date: "2026-03-31" };

function openEye() {
  renderWithI18n(<KpiHero period={PERIOD} periodLabel="March" />);
  const eye = document.querySelector('[aria-controls="dropdown-excluded-categories"]');
  if (eye) fireEvent.click(eye);
  return eye;
}

beforeEach(() => {
  state.leftOut = 0;
  state.excludedCategories = 0;
  state.excludedSpending = 0;
});

describe("the eye on the Income figure", () => {
  it("names both, in two lines, when categories and single bookings are out", () => {
    state.excludedCategories = 2;
    state.leftOut = 1;
    openEye();
    const lines = document.querySelector("[data-excluded-lines]") as HTMLElement;
    expect(lines.textContent).toContain("2 categories are not counted in the totals");
    expect(lines.textContent).toContain("1 single booking is not counted either");
  });

  it("appears for a single booking alone, with the sentence that stands alone", () => {
    state.leftOut = 3;
    const eye = openEye();
    expect(eye, "the eye is there with no excluded category").not.toBeNull();
    const lines = document.querySelector("[data-excluded-lines]") as HTMLElement;
    expect(lines.textContent).toBe("3 single bookings are not counted in the totals");
    expect(screen.queryByText("Excluded categories")).toBeNull();
  });

  it("counts only what was left out of Income, never a spending category (#1338, B7)", () => {
    state.excludedCategories = 1;
    state.excludedSpending = 2;
    openEye();
    const lines = document.querySelector("[data-excluded-lines]") as HTMLElement;
    expect(lines.textContent).toContain("1 category is not counted in the totals");
    expect(lines.textContent).not.toContain("3 categories");
  });

  it("is not there when only spending is left out", () => {
    state.excludedSpending = 2;
    expect(openEye()).toBeNull();
  });

  it("is not there when nothing is out", () => {
    expect(openEye()).toBeNull();
  });
});
