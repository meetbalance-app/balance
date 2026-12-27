import type { RecurringExpense } from "@/lib/types";

export type RecurringTab = "subscriptions" | "fixed";

/**
 * The tab a recurring payment is filed under — ONE RULE for every surface (#1338), the same the
 * server's `recurring_expenses.effective_tab` applies to the report and the copilot: the reader's
 * own choice first, then the detector's fixed-cost flag, then its subscription flag, and what is
 * neither is a fixed cost.
 *
 * The desktop card applied it and the phone read the two flags alone, so a payment the reader had
 * moved to Subscriptions stayed a fixed cost on the phone, and one with neither flag was on
 * neither tab. `override` is a choice this screen holds before the server has it (the desktop
 * card's own state); without it the stored `tab_override` decides.
 */
export function recurringTab(
  r: Pick<RecurringExpense, "tab_override" | "is_fixed_cost" | "is_subscription">,
  override?: RecurringTab,
): RecurringTab {
  const chosen = override ?? r.tab_override;
  if (chosen === "subscriptions" || chosen === "fixed") return chosen;
  if (r.is_fixed_cost) return "fixed";
  if (r.is_subscription) return "subscriptions";
  return "fixed";
}
