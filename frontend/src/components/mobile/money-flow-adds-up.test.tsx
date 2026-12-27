/**
 * The phone's Geldstroom adds up to its own net (#1685).
 *
 * THE DEFECT, measured in the re-measurement of #1538: "Income € 75" was followed straight by
 * "Net −€ 82". The card drew the six largest categories and nothing else, so spending with no
 * category and every category past the sixth were in the net and on no line. A reader adding the
 * lines up got a different answer from the one printed under them.
 *
 * THE DESKTOP WATERFALL'S RULE (`cashflow-waterfall.tsx`): Uncategorized joins the posts as an
 * ordinary post, the posts past the named ones fold into one "Other categories" line, and the net
 * is income minus the breakdown's `total_spend` — the figure those lines add up to.
 *
 * Each case names the lines it found, so a card that drew nothing cannot pass, and checks the sum
 * with the fixture's own amounts: income minus every expense line is the net on the card.
 */
import { renderWithI18n as render } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import type { CategoryBreakdown } from "@/lib/types";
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

const state = {
  summary: undefined as unknown,
  breakdown: undefined as unknown,
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  const answered = (data: unknown) => ({
    data,
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  });
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useDashboardSummary: () => answered(state.summary),
    // Both shapes of the one `/dashboard/categories` read: the slices alone, and the whole
    // answer with its totals. The card may read either; the figures are the same.
    useCategoryBreakdown: () =>
      answered((state.breakdown as { items: CategoryBreakdown[] } | undefined)?.items),
    useCategoryBreakdownFull: () => answered(state.breakdown),
  };
});

import { MoneyFlowCard } from "./mobile-dashboard-cards";

const PERIOD = { from_date: "2026-09-01", to_date: "2026-09-25", label: "September 2026" };

/** The card's lines as [label, value text], in the order drawn: every row above the net. */
function lines(root: HTMLElement): [string, string][] {
  return Array.from(root.querySelectorAll<HTMLElement>(".h-2")).map((track) => {
    const head = track.previousElementSibling!;
    return [head.children[0]!.textContent ?? "", head.children[1]!.textContent ?? ""];
  });
}

/** The net printed on the card's last line. */
function net(root: HTMLElement): string {
  const label = Array.from(root.querySelectorAll("span")).find(
    (s) => s.textContent === en.mobile.net,
  );
  return label?.nextElementSibling?.textContent ?? "";
}

const signed = (value: number) => `${value < 0 ? "−" : "+"}${formatEur(Math.abs(value), "row")}`;

beforeEach(() => {
  state.summary = undefined;
  state.breakdown = undefined;
});

describe("the phone's Geldstroom (#1685)", () => {
  it("draws the spending with no category on a line of its own", () => {
    // The measured day: € 75 in, € 157 out, of which € 50 in a category.
    state.summary = { total_income_month: 75, total_expenses_month: 157, cashflow_month: -82 };
    state.breakdown = {
      items: [item("cat_groceries", "Groceries", 50)],
      grand_total: 50,
      uncategorized_total: 107,
      total_spend: 157,
    };
    const { container } = render(<MoneyFlowCard period={PERIOD} />);

    const uncategorized = en.categoryNames.cat_uncategorized;
    expect(lines(container)).toEqual([
      [en.mobile.income, formatEur(75, "sum")],
      [uncategorized, `−${formatEur(107, "row")}`],
      ["Groceries", `−${formatEur(50, "row")}`],
    ]);
    // Income minus every expense line is the net on the card.
    expect(net(container)).toBe(signed(75 - 107 - 50));
  });

  it("folds the categories past the sixth into one line, so the lines still add up", () => {
    const totals = [400, 300, 200, 150, 120, 100, 60, 40];
    const names = ["Rent", "Food", "Car", "Kids", "Sport", "Gifts", "Books", "Plants"];
    const spend = totals.reduce((s, x) => s + x, 0); // 1,370
    state.summary = {
      total_income_month: 2000,
      total_expenses_month: spend,
      cashflow_month: 2000 - spend,
    };
    state.breakdown = {
      items: names.map((name, i) => item(`cat_${String(i).padStart(2, "0")}`, name, totals[i]!)),
      grand_total: spend,
      uncategorized_total: 0,
      total_spend: spend,
    };
    const { container } = render(<MoneyFlowCard period={PERIOD} />);

    const drawn = lines(container);
    expect(drawn.map(([label]) => label)).toEqual([
      en.mobile.income,
      ...names.slice(0, 6),
      en.moneyFlow.otherCategories,
    ]);
    expect(drawn.at(-1)![1], "Books and Plants together").toBe(`−${formatEur(60 + 40, "row")}`);
    const expenseLines = [...totals.slice(0, 6), 60 + 40];
    expect(expenseLines.reduce((s, x) => s + x, 0)).toBe(spend);
    expect(net(container)).toBe(signed(2000 - spend));
  });

  it("draws no line for what is not there", () => {
    // The non-vacuity half: no Uncategorized line without uncategorized spending, and no rest
    // line under six categories.
    state.summary = { total_income_month: 500, total_expenses_month: 80, cashflow_month: 420 };
    state.breakdown = {
      items: [item("cat_food", "Food", 80)],
      grand_total: 80,
      uncategorized_total: 0,
      total_spend: 80,
    };
    const { container } = render(<MoneyFlowCard period={PERIOD} />);

    expect(lines(container).map(([label]) => label)).toEqual([en.mobile.income, "Food"]);
    expect(net(container)).toBe(signed(420));
  });

  it("draws both kinds of uncategorized as one line when a row is filed under it (#2011)", () => {
    /* `uncategorized_total` is the spending with no category plus the row filed under
       Uncategorized. With that row in the list the card drew it alone, € 30 of € 107, and the
       lines no longer came to the net. */
    state.summary = { total_income_month: 75, total_expenses_month: 157, cashflow_month: -82 };
    state.breakdown = {
      items: [
        item("cat_groceries", "Groceries", 50),
        item("cat_uncategorized", "Filed under Uncategorized", 30),
      ],
      grand_total: 50,
      uncategorized_total: 107,
      total_spend: 157,
    };
    const { container } = render(<MoneyFlowCard period={PERIOD} />);

    expect(lines(container)).toEqual([
      [en.mobile.income, formatEur(75, "sum")],
      [en.categoryNames.cat_uncategorized, `−${formatEur(107, "row")}`],
      ["Groceries", `−${formatEur(50, "row")}`],
    ]);
    expect(net(container)).toBe(signed(75 - 107 - 50));
  });
});
