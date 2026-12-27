import { ApiError } from "@/lib/api";

/* WHY THE BOARD REFUSED A WRITE, in the reader's language (#2227). Allocate, adjust and move refuse
   an envelope the month's board does not show, and a new row in a closed month (#2187), each with a
   code beside the server's English sentence; a failure that names none keeps the surface's line. */
const BOARD_REFUSALS: Record<string, string> = {
  "budgets.off_board.archived": "budgets.refused.archived",
  "budgets.off_board.put_aside": "budgets.refused.putAside",
  "budgets.off_board.group_budgeted": "budgets.refused.groupBudgeted",
  "budgets.off_board.no_budget": "budgets.refused.noBudget",
  "budgets.month_closed": "budgets.refused.monthClosed",
};

/** The message key of the board's reason for a failed budget write, if it gave one. */
export function refusalKey(error: unknown): string | undefined {
  return error instanceof ApiError && error.code ? BOARD_REFUSALS[error.code] : undefined;
}
