"use client";

import Link from "next/link";

import { useT } from "@/lib/i18n/context";

/**
 * HER COUNTERPART LINE (#909, ruling of 19 September 2026). The board's Budgeted figure carries
 * "from the monthly plan · € 4.080" and jumps to the Budgets dialog; the Budgets card carries
 * this — "this month · Envelopes" — and jumps to the board. Two figures over the same month,
 * each naming the other, and no sub-text under either head (#997 stands).
 *
 * Its own module so the guarded card only mounts it: the text, the key and the target live
 * where they can be tested and read, and the money card gains one line.
 */
export function BudgetEnvelopesCounterpart() {
  const t = useT();
  return (
    <Link
      href="/budgets"
      className="underline decoration-border-strong underline-offset-[3px] transition-colors hover:text-text-primary"
    >
      {t("budget.thisMonthEnvelopes")}
    </Link>
  );
}
