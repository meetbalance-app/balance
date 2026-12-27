/**
 * On the phone, a withheld budget percentage is the dash, not the category's own (#2107, item 6).
 *
 * THE DEFECT. A category's drilldown printed `budget_used_pct_rollup ?? budget_used_pct`. The server
 * always sends the rollup, the envelope board's percentage, and sends it null only where the board
 * withheld the ceiling (#1954). The `??` then printed the category's own spend over its plan, 20 %,
 * with its bar and its tone, for a percentage nobody could measure.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CategoryBreakdown, CategoryBreakdownResponse } from "@/lib/types";
import { NOT_MEASURED } from "@/lib/utils";

function groceries(rollup: number | null): CategoryBreakdown {
  return {
    category_id: "cat_groceries",
    category_name: "Groceries",
    parent_id: null,
    total: 20,
    color: null,
    icon: null,
    percentage: 100,
    budget: 100,
    budget_used_pct: 20,
    budget_used_pct_rollup: rollup,
  };
}

const served: { answer: CategoryBreakdownResponse } = {
  answer: {
    base_currency: "EUR",
    items: [groceries(null)],
    grand_total: 20,
    uncategorized_total: 0,
    total_spend: 20,
  },
};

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

vi.mock("next/navigation", () => ({
  usePathname: () => "/reports",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useCategoryBreakdown: () => ({ data: served.answer.items, isLoading: false, isError: false }),
    useCategoryBreakdownFull: () => ({ data: served.answer, isLoading: false, isError: false }),
  };
});

import { MobileReports } from "./mobile-reports";

/** The drilldown's budget line under the opened Groceries row: its text and its bars. */
function budgetLine(): { text: string; bars: number } {
  const { container } = render(<MobileReports />);
  fireEvent.click(screen.getByLabelText("Categories"));
  const row = Array.from(container.querySelectorAll<HTMLElement>("button.w-full")).find((b) =>
    b.textContent?.includes("Groceries"),
  );
  fireEvent.click(row!);
  const line = row!.querySelector(".mt-3 .mt-3");
  return { text: line?.textContent ?? "", bars: line?.querySelectorAll(".h-2").length ?? 0 };
}

beforeEach(() => {
  served.answer = { ...served.answer, items: [groceries(null)] };
});

describe("a withheld budget percentage on the phone (#2107)", () => {
  it("prints the dash and draws no bar where the board withheld the percentage", () => {
    const { text, bars } = budgetLine();
    // Before: "Groceries20%" with a bar, the category's own spend over its plan.
    expect(text).toContain(NOT_MEASURED);
    expect(text).not.toContain("20%");
    expect(bars).toBe(0);
  });

  it("prints the board's percentage with its bar where it has one", () => {
    served.answer = { ...served.answer, items: [groceries(40)] };
    const { text, bars } = budgetLine();
    expect(text).toContain("40%");
    expect(bars).toBe(1);
  });
});
