import type { AccountRead } from "@/lib/types";

/**
 * WHETHER AN ACCOUNT'S BALANCE COUNTS IN TODAY'S FIGURES: the server's `Account.counts_in_totals`
 * (#1078). Active, not hidden, not left out (`counts_in`) and not closed (`closed_on`; a closing day
 * is never after today). `GET /accounts` lists a closed and a left-out account beside the rest, so
 * a screen that shows balances as parts of the totals reads this, not the list.
 */
export function countsToday(account: AccountRead): boolean {
  return (
    account.is_active &&
    !account.hidden_by_user &&
    account.counts_in !== false &&
    !account.closed_on
  );
}
