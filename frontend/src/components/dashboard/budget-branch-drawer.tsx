"use client";

import { useCategoryName } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { BudgetEnvelopeItem } from "@/lib/types";
import { formatEur } from "@/lib/utils";

/**
 * The drawer under a budgeted category's row on the dashboard card: where within the branch the
 * month's money went (her answer of 20 September 2026, #1255).
 *
 * THE ROW CARRIES ENVELOPE WORDS AND COMES FROM THE BOARD; THE DRAWER CARRIES CATEGORY WORDS. One
 * line per subcategory that spent, gross; one line for what was booked directly on the category
 * itself; and one line "back" when the branch had a refund — always on that line, whichever
 * subcategory was refunded, so the same fact is never in two places by halves. With those three
 * kinds the drawer adds up to the row: own + lines − back = the envelope's net Spent, to the cent,
 * because the board reads all three with the same filters (the owner's rule: a drawer that does
 * not add up is a visible error).
 *
 * A distribution, not a provenance popover: rounded amounts, no cents (R12).
 */
export function BudgetBranchDrawer({ item }: { item: BudgetEnvelopeItem }) {
  const t = useT();
  const catName = useCategoryName();
  const name = catName(item.category_id, item.category_name);
  return (
    <>
      <span className="label-group">{t("budget.drawerBranch", { name })}</span>
      <div className="flex flex-col gap-[9px]" data-testid="budget-branch-drawer">
        {item.branch_lines.map((line) => (
          <div
            key={line.category_id}
            className="flex items-center justify-between gap-3 pl-3 text-[13px] leading-[17px]"
          >
            <span className="truncate text-text-primary">
              {catName(line.category_id, line.category_name)}
            </span>
            <span className="num tabular text-text-primary">
              {formatEur(line.spent_gross, "row")}
            </span>
          </div>
        ))}
        {(item.own_spent_gross === null || item.own_spent_gross > 0.005) && (
          <div className="flex items-center justify-between gap-3 pl-3 text-[13px] leading-[17px]">
            <span className="truncate text-text-muted">{t("budget.drawerDirect", { name })}</span>
            <span className="num tabular text-text-primary">
              {formatEur(item.own_spent_gross, "row")}
            </span>
          </div>
        )}
        {(item.refunded_amount === null || item.refunded_amount > 0.005) && (
          /* THE MINUS IN THE ORDINARY INK: a refund is a spend undone, not an expense and not a
             warning — the same rule as the board row's net figure (#1236). */
          <div className="flex items-center justify-between gap-3 pl-3 text-[13px] leading-[17px]">
            <span className="truncate text-text-muted">{t("budget.drawerBack")}</span>
            <span className="num tabular text-text-primary">
              {formatEur(item.refunded_amount === null ? null : -item.refunded_amount, "row")}
            </span>
          </div>
        )}
      </div>
    </>
  );
}
