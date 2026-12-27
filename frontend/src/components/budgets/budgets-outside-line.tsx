"use client";

import Link from "next/link";

import { useBudgetEnvelopes } from "@/hooks/use-api";
import { daysInMonth, monthKeyOf } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { formatEur } from "@/lib/utils";

/**
 * One line under the board: the categories that spent this month without an envelope, and what
 * they spent together (#1079, F29).
 *
 * HER ANSWER OF 20 SEPTEMBER 2026: *"één regel onder aan het bord — '4 categorieën zonder envelop
 * · € 312 deze maand' met een route naar die lijst. Niet een blok op het bord: het bord gaat over
 * enveloppen, en dit is een telling van wat er buiten valt."* So a line and never a card, and only
 * while something falls outside: a month in which every euro reached an envelope has nothing to
 * count.
 *
 * THE SERVER COUNTS, THIS ONLY SAYS IT. `outside_category_ids` and `outside_spent` come with the
 * board, read off the rows its walk kept, so a euro of spend is on a row or on this line and never
 * on both. A withheld sum (a currency with no rate) keeps the count and drops the amount rather
 * than print a figure nobody measured.
 *
 * THE ROUTE IS THE LIST SHE NAMES: the transactions of exactly those categories in the month on
 * screen, through the keys the transaction list already reads (`txn_cats`, `from`, `to`), and in
 * the board's own scope (`txn_scope=budget`, #2825, DRL-2): without it the list also held and
 * summed the rows on a hidden account and those left out of the totals, which this line never
 * counted.
 *
 * Its own module so the guarded screen only mounts it, as the Budgets card does with its
 * counterpart line: the text, the keys and the route live where they can be tested.
 */
export function BudgetsOutsideLine({ monthKey }: { monthKey: string }) {
  const t = useT();
  const board = useBudgetEnvelopes(monthKey).data;
  const ids = board?.outside_category_ids ?? [];
  if (ids.length === 0) return null;

  const spent = board?.outside_spent ?? null;
  const clauses = [t("budgets.outside.categories", { count: ids.length })];
  if (spent !== null) {
    /* A MONTH THAT IS NOT THIS ONE IS NAMED, in the reader's language: "this month" under June's
       board would be a claim about another month. */
    const month = new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(
      new Date(Number(monthKey.slice(0, 4)), Number(monthKey.slice(5, 7)) - 1, 1),
    );
    clauses.push(
      monthKey === monthKeyOf(installationToday())
        ? t("budgets.outside.thisMonth", { amount: formatEur(spent, "row") })
        : t("budgets.outside.inMonth", { amount: formatEur(spent, "row"), month }),
    );
  }

  const route = new URLSearchParams({
    txn_cats: ids.join(","),
    from: `${monthKey}-01`,
    to: `${monthKey}-${String(daysInMonth(monthKey)).padStart(2, "0")}`,
    txn_scope: "budget",
  });

  return (
    <p
      data-outside-envelopes={ids.length}
      className="mt-[12px] text-[13px] leading-[1.4] text-text-secondary"
    >
      <Link
        href={`/transactions?${route.toString()}`}
        className="underline decoration-border-strong underline-offset-[3px] transition-colors hover:text-text-primary"
      >
        {clauses.join(" · ")}
      </Link>
    </p>
  );
}
