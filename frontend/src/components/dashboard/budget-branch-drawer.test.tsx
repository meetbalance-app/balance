import { renderWithI18n, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import type { BudgetEnvelopeItem } from "@/lib/types";
import { NOT_MEASURED } from "@/lib/utils";

import { BudgetBranchDrawer } from "./budget-branch-drawer";

vi.mock("@/hooks/use-api", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
}));

const item = (over: Partial<BudgetEnvelopeItem>): BudgetEnvelopeItem =>
  ({
    envelope_id: "env_1",
    month_key: "2026-09",
    category_id: "cat_groceries",
    category_name: "Groceries",
    category_color: null,
    category_icon: null,
    parent_id: null,
    parent_name: null,
    rollover_enabled: true,
    status: "open",
    opening_balance: 0,
    budgeted_amount: 300,
    spent_amount: 188,
    available_amount: 112,
    refunded_amount: 12,
    own_spent_gross: 44,
    branch_lines: [
      { category_id: "cat_supermarket", category_name: "Supermarket", spent_gross: 120 },
      { category_id: "cat_bakery", category_name: "Bakery", spent_gross: 36 },
    ],
    target_amount: null,
    target_type: null,
    target_date: null,
    target_due_day: null,
    target_snoozed_month: null,
    note: null,
    target_needed: 0,
    suggested_allocation: 0,
    planned_amount: 0,
    planned_count: 0,
    planned_unmeasured: false,
    planned_next_date: null,
    expected_end_of_month: null,
    ...over,
  }) as BudgetEnvelopeItem;

/**
 * HER DRAWER (20 September 2026, #1255): one line per subcategory, gross; one for what was booked
 * directly on the category; one "back" line when the branch had a refund. Together they add up
 * to the row — 120 + 36 + 44 − 12 = 188.
 */
describe("BudgetBranchDrawer", () => {
  it("lists the subcategories, the direct line and the back line, adding up to the row", () => {
    const { container } = renderWithI18n(<BudgetBranchDrawer item={item({})} />);
    const text = container.textContent ?? "";
    expect(text).toContain("Supermarket");
    expect(text).toContain("120");
    expect(text).toContain("Bakery");
    expect(text).toContain("36");
    expect(text).toContain("directly on Groceries");
    expect(text).toContain("44");
    expect(text).toContain("back");
    expect(text).toMatch(/[-−]\s?€\s?12/);
    // The three kinds add up to the row's net spent.
    expect(120 + 36 + 44 - 12).toBe(188);
  });

  it("leaves out what did not happen: no direct line without direct spend, no back line without a refund", () => {
    renderWithI18n(<BudgetBranchDrawer item={item({ own_spent_gross: 0, refunded_amount: 0 })} />);
    expect(screen.queryByText(/directly on/)).toBeNull();
    expect(screen.queryByText(/^back$/)).toBeNull();
    expect(screen.getByText("Supermarket")).toBeInTheDocument();
  });

  it("keeps the direct line with the dash when what was booked there is withheld (#1850)", () => {
    renderWithI18n(<BudgetBranchDrawer item={item({ own_spent_gross: null })} />);
    const direct = screen.getByText("directly on Groceries").nextElementSibling;
    expect(direct?.textContent).toBe(NOT_MEASURED);
  });

  it("keeps the back line with the dash when what came back is withheld (#1957)", () => {
    renderWithI18n(
      <BudgetBranchDrawer item={item({ spent_amount: null, refunded_amount: null })} />,
    );
    expect(screen.getByText("back").nextElementSibling?.textContent).toBe(NOT_MEASURED);
  });

  it("prints the back line's minus in the ordinary ink, never the expense ink", () => {
    const { container } = renderWithI18n(<BudgetBranchDrawer item={item({})} />);
    const backRow = [...container.querySelectorAll("div")].find((d) =>
      d.textContent?.startsWith("back"),
    );
    const figure = backRow?.querySelector(".num");
    expect(figure?.className).toContain("text-text-primary");
    expect(figure?.className).not.toContain("expense");
  });
});
