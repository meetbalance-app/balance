/**
 * The phone's category views draw a subcategory, as the desktop does (#1582).
 *
 * THE DEFECT. The money-flow card, the Reports categories list and the donut beside it kept only
 * rows WITHOUT a `parent_id`. A breakdown item carries each category's OWN spend, and the endpoint
 * adds a parent at 0 when only its children spent — so rent filed under Housing arrived as Housing
 * 0 (dropped for spending nothing) and Rent 1,200 (dropped for having a parent). Groceries 300 was
 * all that was left, and the phone drew it as the whole, while the desktop waterfall and the
 * Expenses figure both said 1,500.
 *
 * THE RULE NOW is the desktop waterfall's: every item that spent is drawn, a subcategory under its
 * own name. Each case below fails on the old filter, because Rent is missing there and Groceries
 * stands at 100 %. Each also names the rows it found, so a render that drew nothing cannot pass.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import type { CategoryBreakdown } from "@/lib/types";
import { formatEur } from "@/lib/utils";

function item(
  category_id: string,
  category_name: string,
  parent_id: string | null,
  total: number,
): CategoryBreakdown {
  return {
    category_id,
    category_name,
    parent_id,
    total,
    color: null,
    icon: null,
    percentage: 0,
    budget: 0,
    budget_used_pct: 0,
  };
}

/** Housing spent nothing itself; the endpoint adds it at 0 because its child Rent did. */
const BREAKDOWN: CategoryBreakdown[] = [
  item("cat_housing", "Housing", null, 0),
  item("cat_rent", "Rent", "cat_housing", 1200),
  item("cat_groceries", "Groceries", null, 300),
];

/** The Expenses figure the desktop and the KPI print for the same period: 1,200 + 300. */
const SUMMARY = { total_income_month: 5000, total_expenses_month: 1500 };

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
    // A resolver, not a query result — the blanket stub would hand the screens an object.
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    // The whole answer (#1685): the slices and the totals they come to, nothing uncategorised.
    useCategoryBreakdownFull: () => ({
      data: { items: BREAKDOWN, grand_total: 1500, uncategorized_total: 0, total_spend: 1500 },
      isLoading: false,
      isError: false,
    }),
    useDashboardSummary: () => ({ data: SUMMARY, isLoading: false, isError: false }),
  };
});

import { MoneyFlowCard } from "@/components/mobile/mobile-dashboard-cards";
import { MobileReports } from "./mobile-reports";

const PERIOD = { from_date: "2026-01-01", to_date: "2026-01-31", label: "January 2026" };

type Drawn = { name: string; width: number; text: string };

/** Every bar under `root`, with the name and the text of the row that holds it. `rowOf` finds
 *  that row: the money-flow card wraps each bar in a plain block, the Categories list in a button. */
function bars(root: HTMLElement, rowOf: (track: HTMLElement) => HTMLElement | null): Drawn[] {
  return Array.from(root.querySelectorAll<HTMLElement>(".h-2")).map((track) => {
    const row = rowOf(track);
    const fill = track.firstElementChild as HTMLElement | null;
    return {
      name: row?.querySelector("span")?.textContent ?? "",
      width: Number.parseFloat(fill?.style.width ?? ""),
      text: row?.textContent ?? "",
    };
  });
}

/** The donut's legend as [name, share]: the share is the only `tabular-nums` span on the screen. */
function donutLegend(root: HTMLElement): [string, string][] {
  return Array.from(root.querySelectorAll("span.tabular-nums")).map((pct) => [
    pct.previousElementSibling?.textContent ?? "",
    pct.textContent ?? "",
  ]);
}

describe("a subcategory on the phone (#1582)", () => {
  it("is a bar of its own on the money-flow card, so the bars come to the Expenses figure", () => {
    const { container } = render(<MoneyFlowCard period={PERIOD as never} />);
    const drawn = bars(container, (track) => track.parentElement);
    expect(
      drawn.map((row) => row.name),
      "Rent is drawn; Housing, which spent nothing itself, is not",
    ).toEqual(["Income", "Rent", "Groceries"]);
    expect(drawn[1]!.text).toContain(formatEur(1200, "row"));
    expect(drawn[2]!.text).toContain(formatEur(300, "row"));
    // The card scales every bar to the larger of income and expenses: 5,000 here.
    const spent = drawn.slice(1).reduce((sum, row) => sum + row.width, 0);
    expect(spent, "the category bars stand for 1,500 of 5,000").toBeCloseTo((1500 / 5000) * 100, 6);
  });

  it("is a row of its own in the Reports categories list, measured against 1,500", () => {
    const { container } = render(<MobileReports />);
    fireEvent.click(screen.getByLabelText("Categories"));
    const drawn = bars(container, (track) => track.closest("button"));
    expect(drawn.map((row) => row.name)).toEqual(["Rent", "Groceries"]);
    expect(drawn[0]!.text).toContain(formatEur(1200, "row"));
    expect(drawn[0]!.width, "Rent is 1,200 of 1,500").toBeCloseTo(80, 6);
    expect(drawn[1]!.width, "Groceries is 300 of 1,500, not the whole").toBeCloseTo(20, 6);
  });

  it("is a slice of its own in the donut, and every slice is a share of 1,500", () => {
    const { container } = render(<MobileReports />);
    expect(donutLegend(container)).toEqual([
      ["Rent", "80%"],
      ["Groceries", "20%"],
    ]);
  });
});
