/**
 * The phone's Categories list shows Uncategorized at the donut's figure (#2107, item 5).
 *
 * THE DEFECT. The donut draws one Uncategorized slice, `uncategorized_total`: the spending with no
 * category AND the row filed under Uncategorized (#2011). The list beside it listed that row at its
 * own total, € 20 against the donut's € 50, and with no such row it listed no Uncategorized at all
 * while the donut drew € 250 of it. The list now takes the donut's figure for it.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import type { CategoryBreakdown, CategoryBreakdownResponse, CategoryTrendMonth } from "@/lib/types";
import { formatEur } from "@/lib/utils";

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

/** € 650 out: Rent 600, a row filed under Uncategorized of 20, and 30 with no category. */
const FILED: CategoryBreakdownResponse = {
  base_currency: "EUR",
  items: [
    item("cat_rent", "Rent", 600),
    item("cat_uncategorized", "Filed under Uncategorized", 20),
  ],
  grand_total: 600,
  uncategorized_total: 50,
  total_spend: 650,
};
const served: { answer: CategoryBreakdownResponse } = { answer: FILED };

/** Every category's trend: twelve months, € 20 in March. Each id the screen asks it for is noted. */
const TREND: CategoryTrendMonth[] = Array.from({ length: 12 }, (_, i) => ({
  base_currency: "EUR",
  month: i + 1,
  total: i === 2 ? 20 : 0,
}));
const trendAskedFor: (string | null)[] = [];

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
    useCategoryTrend: (id: string | null) => {
      trendAskedFor.push(id);
      return { data: id ? TREND : undefined, isLoading: false, isError: false };
    },
  };
});

import { MobileReports } from "./mobile-reports";

/** The list's rows as [name, amount, bar width]. */
function listed(root: HTMLElement): [string, string, number | null][] {
  fireEvent.click(screen.getByLabelText("Categories"));
  return Array.from(root.querySelectorAll<HTMLButtonElement>("button.w-full")).map((row) => {
    const bar = row.querySelector<HTMLElement>(".h-2")?.firstElementChild as HTMLElement | null;
    return [
      row.querySelector("span")?.textContent ?? "",
      row.querySelector(".text-text-secondary")?.textContent ?? "",
      bar ? Number.parseFloat(bar.style.width) : null,
    ];
  });
}

/** The donut's legend as [name, share]. */
function donutLegend(root: HTMLElement): [string, string][] {
  return Array.from(root.querySelectorAll("span.tabular-nums")).map((pct) => [
    pct.previousElementSibling?.textContent ?? "",
    pct.textContent ?? "",
  ]);
}

const UNCATEGORIZED = en.categoryNames.cat_uncategorized;

beforeEach(() => {
  served.answer = FILED;
  trendAskedFor.length = 0;
});

describe("the phone's Uncategorized is the donut's (#2107)", () => {
  it("lists Uncategorized at the remainder the donut draws, not at the filed row's own total", () => {
    const { container } = render(<MobileReports />);
    expect(donutLegend(container)).toContainEqual([UNCATEGORIZED, "8%"]);
    const rows = listed(container);
    // Before: ["Filed under Uncategorized", "€20"], the row's own total.
    expect(rows.map(([name, amount]) => [name, amount])).toEqual([
      ["Rent", formatEur(600, "row")],
      [UNCATEGORIZED, formatEur(50, "row")],
    ]);
    // jsdom 31 rounds the style percentage the share is read from to four decimals.
    expect(rows[1]![2], "50 of 650").toBeCloseTo((50 / 650) * 100, 3);
  });

  it("lists Uncategorized when no row is filed under it but the donut draws it", () => {
    served.answer = {
      ...FILED,
      items: [item("cat_rent", "Rent", 600)],
      uncategorized_total: 250,
      total_spend: 850,
    };
    const { container } = render(<MobileReports />);
    expect(listed(container).map(([name, amount]) => [name, amount])).toEqual([
      ["Rent", formatEur(600, "row")],
      [UNCATEGORIZED, formatEur(250, "row")],
    ]);
  });

  it("lists no Uncategorized when there is no remainder", () => {
    served.answer = {
      ...FILED,
      items: [item("cat_rent", "Rent", 600)],
      uncategorized_total: 0,
      total_spend: 600,
    };
    const { container } = render(<MobileReports />);
    expect(listed(container).map(([name]) => name)).toEqual(["Rent"]);
  });

  /* ITS LINE OPENS NO TREND. The per-month trend is read per category id, and the spending with no
     category has none, so under a line of € 50 it drew the filed row's € 20, and under the € 250
     with no row filed twelve empty months. */
  it.each([
    ["a row filed under it", FILED],
    [
      "no row filed under it",
      {
        ...FILED,
        items: [item("cat_rent", "Rent", 600)],
        uncategorized_total: 250,
        total_spend: 850,
      },
    ],
  ])("opens no month trend under Uncategorized, with %s", (_case, answer) => {
    served.answer = answer;
    const { container } = render(<MobileReports />);
    listed(container);
    const line = (name: string) =>
      Array.from(container.querySelectorAll<HTMLButtonElement>("button.w-full")).find(
        (row) => row.querySelector("span")?.textContent === name,
      )!;
    const monthBars = () => container.querySelectorAll(".h-\\[70px\\] > div");
    fireEvent.click(line(UNCATEGORIZED));
    expect(monthBars()).toHaveLength(0);
    expect(trendAskedFor).not.toContain("cat_uncategorized");
    // The same stub under Rent draws its twelve months: the check above can see bars.
    fireEvent.click(line("Rent"));
    expect(monthBars()).toHaveLength(12);
  });
});
