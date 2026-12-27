"use client";

import { useBalanceAdjustments } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { AccountRead } from "@/lib/types";
import { formatEur } from "@/lib/utils";

/**
 * When someone last STATED what this account holds — the designer's second place, 10 September 2026.
 *
 * WHY IT EXISTS AT ALL. `AccountBalanceAdjustment` has recorded old, new, difference, reason and
 * date since the beginning, with no limit and no pruning, and it was on no screen. Two comments in
 * this directory already describe it as "the correction table" beside `WhyItMoved` — the panel was
 * reasoned about, referred to, and never built. That is the whole of her question 8: two kinds of
 * history we keep completely and show nowhere.
 *
 * IT IS A TIMELINE, NOT A LEDGER, and that distinction is hers and it is load-bearing. A
 * restatement is not a transaction and cannot be made into one:
 *
 *     "Bij ons is een saldo een gesteld feit en geen som. Een herstelling wijzigt dat feit; er
 *      beweegt geen geld. Er valt niets te boeken en alleen iets te tonen."
 *
 * That was measured before it was ruled: a counter-entry was built on 10 September and taken back
 * out the same day, because no flag makes a forged row neutral to the transfer matcher — with one
 * it is read as the other half of a real transfer, with the other it blocks that transfer. Both
 * times a stated balance of € 5.500 read as € 5.500 where it had to be € 6.000. So there is nothing
 * to post here, only something to show. `test_a_counted_balance_reaches_the_budget.py` carries both
 * measurements.
 *
 * HER ROW, VERBATIM: `3 sep · geteld saldo bijgesteld · € 5.500 → € 6.000 · "kasgeld meegeteld"`.
 * Same form as the envelope column next door — date, sentence, quiet ink — because they are two
 * places and one shape.
 *
 * NO WINDOW, hers. The endpoint caps at 500 rows and
 * this shows the most recent ten; what is not shown is a length, never a date cut-off, so nothing
 * silently expires.
 *
 * IT RENDERS NOTHING WHERE THERE IS NOTHING, which is most accounts: a synced account is restated
 * only by a reconcile, and a hand-kept one only when its owner counts. An empty panel in a drawer
 * that already carries four is worse than no panel.
 */
export function BalanceRestatements({ account }: { account: AccountRead }) {
  const t = useT();
  const history = useBalanceAdjustments(account.id);
  const rows = (history.data ?? []).slice(0, 10);

  if (rows.length === 0) return null;

  return (
    <div className="rounded-[11px] border border-border bg-bg-tint px-[12px] py-[11px]">
      <div className="label-micro">{t("accountsPanel.restated.title")}</div>
      <div className="mt-[8px] flex flex-col">
        {rows.map((row) => (
          <div
            key={row.id}
            className="grid grid-cols-[52px_minmax(0,1fr)] items-baseline gap-[10px] border-t border-border-soft py-[6px] first:border-t-0 first:pt-0"
          >
            <span className="text-[10.5px] text-text-muted">{dayAndMonth(row.created_at)}</span>
            <span className="text-[11.5px] text-text-secondary [text-wrap:pretty]">
              {t("accountsPanel.restated.said", {
                from: formatEur(row.old_balance, "row", account.currency),
                to: formatEur(row.new_balance, "row", account.currency),
              })}
              {row.reason?.trim() ? (
                <> · {t("accountsPanel.restated.because", { reason: row.reason.trim() })}</>
              ) : null}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * `3 sep` — the day and the month, off the LOCAL clock.
 *
 * `created_at` is a naive UTC stamp, and a restatement made at 00:30 in Amsterdam is 22:30 on the
 * previous day in UTC. Reading the date out of the string would name the wrong day for every entry
 * made after midnight; `check-local-dates.mjs` is the gate that says so.
 */
function dayAndMonth(stamp: string): string {
  const when = new Date(stamp);
  return new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short" }).format(when);
}
