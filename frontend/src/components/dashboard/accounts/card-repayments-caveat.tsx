"use client";

import { useTransactions } from "@/hooks/use-api";
import { CardCaveat } from "@/components/dashboard/card-states";
import type { AccountRead } from "@/lib/types";

/**
 * A hand-kept card whose balance is only its repayments says so — #550 instance 5, from #594.
 *
 * THE STATE, NEVER AN AMOUNT. Nothing syncs a card you keep by hand, so its purchases never reach
 * this app. Record the monthly repayments and the balance climbs with every one of them while the
 * spending they settled is nowhere — the figure stops being what you owe, and net worth carries it
 * as money held. The condition is exactly that state: hand-kept, kind `card`, a balance standing
 * above zero, and NO expense ever recorded on it.
 *
 * NO THRESHOLD, like the other four. A euro bound would fire on a legitimately prepaid card and
 * miss a small one, and a caveat that cries too often loses the honesty it was built to add. The
 * `> HALF_A_CENT` test is not a threshold either — it is the same comparison the server makes on
 * this very field (`card_balance.is_unverified`, against `MONEY_EPSILON`), and it is what keeps the
 * caveat off a card the reader typed a DEBT into, which is the correct way to keep one.
 *
 * WHY THE QUERY LIVES BEHIND A MOUNT. `useTransactions` takes no `enabled`, so the only gating
 * available is whether this component renders at all. The caller tests the free half of the
 * condition — the fields already in hand — and mounts this only then, so a panel of ordinary
 * accounts issues no extra request and a card standing at or below zero issues none either.
 *
 * WHAT IT DELIBERATELY DOES NOT COVER, so the next reader does not widen it: the shape where the
 * reader records NOTHING on the card. There the balance stays the figure they stated and no total
 * is overstated — the debt is unknown, which is an omission rather than a wrong number. Saying
 * something there would need evidence from the PAYING account, which is a different shape from the
 * five this register holds.
 */

/** Half a cent — the server's `MONEY_EPSILON`. Money is Float (ADR-0003), so a settled card sits
 *  at a rounding residue rather than at zero. */
const HALF_A_CENT = 0.005;

/** One row is enough: the question is whether an expense EXISTS, and the response carries `total`. */
const ONE_ROW = 1;

/** True for the half of the condition that costs nothing — the caller uses it to decide the mount. */
export function couldBeOnlyRepayments(account: AccountRead, balance: number): boolean {
  return (
    account.is_manual &&
    account.manual_account_kind === "card" &&
    Number.isFinite(balance) &&
    balance > HALF_A_CENT
  );
}

export function CardRepaymentsCaveat({ account }: { account: AccountRead }) {
  /* `exclude_internal` MUST BE FALSE. A purchase on a card is never internal, but a refund or a
     correction the reader marked internal is still a debit ON this card — and with the server's
     default of true, one of those would leave the caveat firing over a card that has in fact seen
     movement. The question here is "has anything ever gone OUT on this card", and that admits no
     exclusions. */
  const { data } = useTransactions({
    account_ids: [account.id],
    direction: "debit",
    exclude_internal: false,
    page_size: ONE_ROW,
  });

  /* Silent until the answer is IN. `data?.total === 0` on an undefined response is false, so a
     pending or failed query shows nothing rather than a caveat built on an empty page — the same
     reason the broker caveat waits for its holdings. */
  if (data?.total !== 0) return null;

  return <CardCaveat limit="cardBalanceIsOnlyRepayments" className="mt-[11px]" />;
}
