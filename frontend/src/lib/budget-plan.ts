import type { CategoryRead } from "@/lib/types";

/**
 * THE MONTHLY PLAN — the figure the Budgets dialog sets and the one a new month starts from — has
 * one definition, here, so the dialog's total and the board's reference to it cannot drift
 * (#909, her ruling of 19 September 2026: "een verwijzing in plaats van een zin", a line beside
 * the opening figure that names where it comes from).
 *
 * The set is the dialog's own: top-level categories that are not income and not one of the four
 * that never carry a spending budget. The income test is the category's own `kind`, set by the
 * server from where it hangs (#1042) — the id prefix it replaced missed a category the reader made
 * under income.
 */
const HIDDEN_CATEGORY_IDS = new Set([
  "cat_internal",
  "cat_uncategorized",
  "cat_salary",
  "cat_income_other",
]);

function isIncomeCategory(cat: CategoryRead): boolean {
  return cat.kind === "income";
}

/** The categories the monthly plan is set on, unsorted — the dialog sorts them for the reader. */
export function planCategories(categories: readonly CategoryRead[] | undefined): CategoryRead[] {
  return (categories ?? []).filter(
    (c) => c.parent_id === null && !HIDDEN_CATEGORY_IDS.has(c.id) && !isIncomeCategory(c),
  );
}

/** Σ `monthly_budget` over the plan's categories as saved; null when one of them is no number. */
export function planTotal(categories: readonly CategoryRead[] | undefined): number | null {
  const plan = planCategories(categories);
  if (plan.some((c) => c.monthly_budget === null)) return null;
  return plan.reduce((sum, c) => sum + (c.monthly_budget! > 0 ? c.monthly_budget! : 0), 0);
}
