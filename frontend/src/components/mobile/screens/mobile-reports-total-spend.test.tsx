/**
 * The phone's Reports shares are shares of the period's spending, not of its categorised part
 * (#1685, the issue's second comment).
 *
 * THE DEFECT. The Categories list and the donut divided each category by the sum of the
 * categorised slices. With € 250 of € 1.000 spent outside any category, Rent at € 600 read 80 %
 * — of a total the reader never sees — while it is 60 % of what went out, and the donut, whose
 * slices came to 100 % of the categorised part, drew Uncategorized nowhere. The breakdown answers
 * with `total_spend`, the figure the Expenses KPI prints, and with `uncategorized_total`; the
 * desktop waterfall draws that remainder as a post of its own.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import type { CategoryBreakdown } from "@/lib/types";

function item(category_id: string, category_name: string, total: number): CategoryBreakdown {
  return {
    category_id,
    category_name,
    parent_id: null,
    total,
    color: null,
    icon: null,
    percentage: 0,
    budget: 0,
    budget_used_pct: 0,
  };
}

/** € 1.000 out: € 750 in two categories, € 250 in none. */
const ANSWER = {
  items: [item("cat_rent", "Rent", 600), item("cat_groceries", "Groceries", 150)],
  grand_total: 750,
  uncategorized_total: 250,
  total_spend: 1000,
};
/** The answer a case serves; the shared one unless the case sets its own. */
const served = { answer: ANSWER };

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
    // Both shapes of the one `/dashboard/categories` read: the slices alone, and the whole
    // answer with its totals.
    useCategoryBreakdown: () => ({ data: served.answer.items, isLoading: false, isError: false }),
    useCategoryBreakdownFull: () => ({ data: served.answer, isLoading: false, isError: false }),
  };
});

import { MobileReports } from "./mobile-reports";

/** The donut's legend as [name, share]: the share is the only `tabular-nums` span on the screen. */
function donutLegend(root: HTMLElement): [string, string][] {
  return Array.from(root.querySelectorAll("span.tabular-nums")).map((pct) => [
    pct.previousElementSibling?.textContent ?? "",
    pct.textContent ?? "",
  ]);
}

beforeEach(() => {
  served.answer = ANSWER;
});

describe("the phone's report shares (#1685)", () => {
  it("measures each category in the list against the period's whole spending", () => {
    const { container } = render(<MobileReports />);
    fireEvent.click(screen.getByLabelText("Categories"));
    const widths = Array.from(container.querySelectorAll<HTMLElement>("button .h-2")).map(
      (track) => [
        track.closest("button")?.querySelector("span")?.textContent ?? "",
        Number.parseFloat((track.firstElementChild as HTMLElement | null)?.style.width ?? ""),
      ],
    );
    // The spending with no category is listed too, at the donut's figure (#2107).
    expect(widths.map(([name]) => name)).toEqual([
      "Rent",
      en.categoryNames.cat_uncategorized,
      "Groceries",
    ]);
    expect(widths[0]![1], "Rent is 600 of 1,000").toBeCloseTo(60, 6);
    expect(widths[1]![1], "no category is 250 of 1,000").toBeCloseTo(25, 6);
    expect(widths[2]![1], "Groceries is 150 of 1,000").toBeCloseTo(15, 6);
  });

  it("gives the donut a slice for the spending with no category, so it comes to the whole", () => {
    const { container } = render(<MobileReports />);
    expect(donutLegend(container)).toEqual([
      ["Rent", "60%"],
      [en.categoryNames.cat_uncategorized, "25%"],
      ["Groceries", "15%"],
    ]);
  });
});

describe("the two kinds of uncategorized are one slice (#2011)", () => {
  it("draws the whole remainder once when a row is also filed under Uncategorized", () => {
    /* `uncategorized_total` holds the spending with no category AND the row filed under
       Uncategorized. With that row in the list the donut drew it alone, at € 100, and the € 150
       with no category went nowhere: the slices came to 85 %. */
    served.answer = {
      ...ANSWER,
      items: [...ANSWER.items, item("cat_uncategorized", "Filed under Uncategorized", 100)],
    };
    const { container } = render(<MobileReports />);
    expect(donutLegend(container)).toEqual([
      ["Rent", "60%"],
      [en.categoryNames.cat_uncategorized, "25%"],
      ["Groceries", "15%"],
    ]);
  });
});
