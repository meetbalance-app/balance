"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useMemo } from "react";

import { useAccountFlows, useTransactions } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { largestMovements } from "@/lib/account-movement";
import type { AccountRead } from "@/lib/types";
import { cn, formatEur, measuredInk, toIsoDate } from "@/lib/utils";
import { installationToday } from "@/lib/dates";
import { ErrorState } from "@/components/dashboard/error-state";

/**
 * Why an account's balance moved — the designer's build prompt of 2026-08-24 (#556), widened
 * to hand-kept accounts by the measurement in #596 (below).
 *
 * The drawer already answered "what is this account" (the own-account switch) and "warn me when"
 * (the threshold). It never answered the question the tester actually asked, which is why the
 * number at the top moved. This block does, in three terms and the two or three biggest movements.
 *
 * EVERY ACCOUNT, AND IT USED TO BE LINKED ONLY. Her prompt gave a reason — "for a hand-kept
 * account the corrections ARE the causes" — and #596 measured it false: on a manual card carrying
 * thirteen typed rows, the balance had moved € 29.960 and the correction table showed zero. A
 * typed transaction adds its own figure to the account's stored balance (`transactions.py`) and
 * writes no `AccountBalanceAdjustment`; those rows come only from a typed correction and from
 * reconcile. So on a hand-kept account the corrections are precisely NOT the causes, and the panel
 * the reader got instead of this one was empty while thirty thousand euros moved.
 *
 * The two are complementary now rather than alternative: the correction table says when someone
 * OVERWROTE the balance, this block says what MOVED it. Both stand in the drawer.
 *
 * The boundary needs nothing new: this panel already renders nothing when the month has no rows,
 * which is the state a hand-kept account sits in between entries.
 *
 * IT MOUNTS INSIDE THE DRAWER, so the query fires when a reader opens one card — not once per card
 * on a panel of twelve. `useTransactions` takes no `enabled`, so lazy mounting is the whole of the
 * gating.
 */

/** Her period, and there is no other: the accounts panel has no period concept to inherit. */
function monthToDate(today = installationToday()): { from_date: string; to_date: string } {
  return {
    from_date: toIsoDate(new Date(today.getFullYear(), today.getMonth(), 1)),
    to_date: toIsoDate(today),
  };
}

/** The list endpoint caps a page at 1000; the terms are the server's over every row (#1850). */
const PAGE_SIZE = 1000;

export function WhyItMoved({ account }: { account: AccountRead }) {
  const t = useT();
  const period = useMemo(() => monthToDate(), []);

  /* `exclude_internal` DEFAULTS TO TRUE on the server. Left alone, every transfer disappears and
     the block prints a net that is wrong by the whole transfers term, with nothing to show for it
     — no row, no error, just a friendlier month. */
  const { data, isLoading } = useTransactions({
    account_ids: [account.id],
    ...period,
    exclude_internal: false,
    page_size: PAGE_SIZE,
  });

  const {
    data: flows,
    isError: flowsFailed,
    refetch: refetchFlows,
  } = useAccountFlows(account.id, period);

  const rows = useMemo(() => data?.items ?? [], [data]);
  const largest = useMemo(() => largestMovements(rows), [rows]);

  if (isLoading || !data) return null;
  if (rows.length === 0) return null;

  /* A page short of the total is the app's documented failure mode: the largest movements are read
     from the page, so say when it is not the whole period. */
  const truncated = data.total > rows.length;
  const net = flows?.net ?? Number.NaN;

  const terms: Array<{ label: string; value: number | null }> = flows
    ? [
        { label: t("moneyFlow.income"), value: flows.income },
        { label: t("moneyFlow.expenses"), value: flows.expenses },
        { label: t("accountsPanel.transfersTerm"), value: flows.transfers },
      ]
    : [];

  return (
    <div className="flex flex-col gap-[10px]">
      <p className="label-group">{t("accountsPanel.whyChangedTitle")}</p>

      {flows ? (
        <>
          {/* THE NET CARRIES THE SIGN because it can go either way. The three terms below do
              not: each is one-directional by construction — income is the positive rows, expenses
              the negative ones — and R28's sign rule says a one-directional amount takes no sign
              at all. Her drawing puts a `+` on Inkomen; the rule is the one that is gated, so the
              rule wins here and she has been told. */}
          <p
            className={cn(
              "num tabular text-[23px] leading-none",
              measuredInk(
                flows.net,
                net > 0 ? "text-income" : net < 0 ? "text-expense" : "text-text-primary",
              ),
            )}
          >
            {formatEur(flows.net, "row", flows.base_currency)}
          </p>

          <dl className="flex flex-col gap-[4px]">
            {terms.map((term) => (
              <div key={term.label} className="flex items-baseline justify-between gap-3">
                <dt className="text-[11.5px] text-text-muted">{term.label}</dt>
                <dd className="num tabular text-[11.5px] text-text-primary">
                  {formatEur(term.value, "row", flows.base_currency)}
                </dd>
              </div>
            ))}
          </dl>
        </>
      ) : flowsFailed ? (
        <ErrorState onRetry={() => void refetchFlows()} />
      ) : (
        <p className="text-[11.5px] text-text-muted">{t("common.loading")}</p>
      )}

      {largest.length > 0 && (
        <div className="flex flex-col gap-[4px] border-t border-border-soft pt-[8px]">
          <p className="label-group">{t("accountsPanel.largestMovements")}</p>
          {largest.map((row) => (
            <div key={row.id} className="flex items-baseline justify-between gap-3">
              <span className="truncate text-[11.5px] text-text-secondary">
                {/* An em dash, not an empty span. All three of these are optional on a row the
                    reader typed by hand, and the add dialog marks only the sum as required — so
                    since this panel started mounting on hand-kept accounts, a row with none of
                    them renders a figure beside nothing at all, which reads as a broken screen
                    rather than as a line without a name. The dash is what the account card's own
                    rows already print for a missing value, so it needs no key. */}
                {row.merchant_clean_name || row.counterparty_name || row.description || "—"}
              </span>
              <span className="num tabular flex-none text-[11.5px] text-text-primary">
                {formatEur(row.amount, "row", row.currency)}
              </span>
            </div>
          ))}
        </div>
      )}

      {truncated && (
        <p className="text-[10.5px] text-text-muted">{t("accountsPanel.partialPeriod")}</p>
      )}

      <Link
        href={`/transactions?txn_accs=${encodeURIComponent(account.id)}`}
        className="inline-flex items-center gap-1 text-[11.5px] text-accent hover:underline"
      >
        {t("accountsPanel.viewAllTransactions")}
        <ArrowRight size={12} />
      </Link>
    </div>
  );
}
