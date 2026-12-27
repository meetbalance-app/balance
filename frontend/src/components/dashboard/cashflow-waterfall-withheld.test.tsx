import { describe, expect, it, vi } from "vitest";

import { renderWithI18n as render } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";
import { formatEur } from "@/lib/utils";
import type { CategoryBreakdown, CategoryBreakdownResponse } from "@/lib/types";

function item(category_id: string, total: number | null): CategoryBreakdown {
  return {
    category_id,
    category_name: category_id,
    color: null,
    icon: null,
    total,
    percentage: 0,
    budget: 0,
    budget_used_pct: 0,
  };
}

const answer: { current: CategoryBreakdownResponse | null } = { current: null };

vi.mock("@/hooks/queries/dashboard", () => ({
  useDashboardSummary: () => ({
    data: { total_income_month: 3000 },
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: 1,
  }),
  useCategoryBreakdownFull: () => ({
    data: answer.current,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: 1,
  }),
}));
vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
}));

import { CashflowWaterfall } from "./cashflow-waterfall";

function draw(next: CategoryBreakdownResponse) {
  answer.current = next;
  return render(<CashflowWaterfall period={{}} periodLabel="September" />).container;
}

describe("the money flow with a withheld post (#1850)", () => {
  it("draws its figures when every post is measured", () => {
    const card = draw({
      base_currency: "EUR",
      items: [item("Rent", 600), item("Groceries", 400)],
      grand_total: 1000,
      uncategorized_total: 0,
      total_spend: 1000,
    });
    expect(card.textContent).toContain(`${en.moneyFlow.expenses} ${formatEur(1000, "row")}`);
  });

  it.each([
    ["the total", null],
    ["a post alone", 1000],
  ])("draws no cascade out of the other posts when %s is withheld", (_case, totalSpend) => {
    const card = draw({
      base_currency: "EUR",
      items: [item("Rent", 600), item("Groceries", null)],
      grand_total: null,
      uncategorized_total: 0,
      total_spend: totalSpend,
    });
    expect(card.textContent).not.toContain(formatEur(600, "row"));
    expect(card.textContent).toContain(en.moneyFlow.emptyMechanism);
  });

  it("draws no cascade when the spending outside any category is withheld", () => {
    const card = draw({
      base_currency: "EUR",
      items: [item("Rent", 600)],
      grand_total: 600,
      uncategorized_total: null,
      total_spend: null,
    });
    expect(card.textContent).toContain(en.moneyFlow.emptyMechanism);
  });
});

describe("the two kinds of uncategorized are one post (#2011)", () => {
  it("draws the whole remainder once when a row is also filed under Uncategorized", () => {
    /* `uncategorized_total` is the spending with no category plus the row filed under
       Uncategorized. With that row in the list the card drew it alone, € 30, and the € 77 with no
       category was on no post while the expenses still counted it. */
    const card = draw({
      base_currency: "EUR",
      items: [
        item("Rent", 600),
        { ...item("cat_uncategorized", 30), category_name: "Filed under Uncategorized" },
      ],
      grand_total: 600,
      uncategorized_total: 107,
      total_spend: 707,
    });
    const posts = Array.from(card.querySelectorAll("span[title]"), (s) => s.getAttribute("title"));
    expect(posts).toEqual([
      `Rent · ${formatEur(-600, "row")}`,
      `${en.categoryNames.cat_uncategorized} · ${formatEur(-107, "row")}`,
    ]);
  });
});

describe("the money flow's posts from savings (#1850)", () => {
  it("adds them in whole cents, not in floats", () => {
    // Income 3,000 pays Rent; the three small posts come out of savings. In floats
    // 0.57 + 0.5 + 0.43 is 1.4999999999999998, which a whole-unit figure prints as 1.
    const card = draw({
      base_currency: "EUR",
      items: [item("Rent", 3000), item("A", 0.57), item("B", 0.5), item("C", 0.43)],
      grand_total: 3001.5,
      uncategorized_total: 0,
      total_spend: 3001.5,
    });
    expect(card.textContent).toContain(
      en.moneyFlow.drawerTrigger.replace("{count}", "3").replace("{amount}", formatEur(1.5, "row")),
    );
  });
});
