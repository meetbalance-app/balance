"use client";

import { useT } from "@/lib/i18n/context";
import type { AccountRead, BalanceCorrection } from "@/lib/types";
import { formatDate, formatEur } from "@/lib/utils";
import { AccountMark } from "./transaction-cells";

/**
 * A balance correction in the list (#1077, F44): the fourth kind in the filter row, and not a
 * booking. The owner's decision of 25 September 2026, and the designer's reading of a restatement
 * before it (`balance-restatements.tsx`): a stated balance was stated anew and no money moved.
 *
 * So the row keeps her four columns but none of a booking's handles — no tick, no panel, no menu,
 * no category. The amount is the change with its sign, in the neutral ink: a correction is neither
 * income nor spending, and the glyph carries the direction. The second line is her restatement
 * sentence, the one the account panel already prints.
 */
export function CorrectionRow({
  correction,
  account,
}: {
  correction: BalanceCorrection;
  account: AccountRead | null;
}) {
  const t = useT();
  const reason = correction.reason?.trim();
  return (
    <tr data-correction-row={correction.id} className="[&>td]:border-b [&>td]:border-border-soft">
      <td className="px-[4px] py-[13px] align-middle">
        <div className="min-w-0">
          <div className="flex min-w-0 items-center gap-1.5">
            <span className="min-w-0 truncate text-[13px] font-medium leading-none text-text-primary">
              {t("transactions.correctionRow")}
            </span>
            <span className="ml-auto mr-3 hidden flex-shrink-0 items-center sm:inline-flex">
              <AccountMark account={account} />
            </span>
          </div>
          <div className="mt-1 hidden min-w-0 items-center gap-1.5 sm:flex">
            <span className="truncate text-[11.5px] leading-none text-text-subtle">
              {t("accountsPanel.restated.said", {
                from: formatEur(correction.old_balance, "exact", correction.currency),
                to: formatEur(correction.new_balance, "exact", correction.currency),
              })}
              {reason ? <> · {t("accountsPanel.restated.because", { reason })}</> : null}
            </span>
          </div>
        </div>
      </td>
      <td className="hidden px-[4px] py-[13px] align-middle sm:table-cell" />
      <td className="hidden px-[4px] py-[13px] text-right align-middle sm:table-cell">
        <div className="tabular whitespace-nowrap text-[13px] text-text-secondary">
          {formatDate(correction.day)}
        </div>
      </td>
      <td className="tabular-nums px-[4px] py-[13px] text-right align-middle">
        <div className="font-amount whitespace-nowrap text-right text-[13px] font-normal tabular-nums text-text-primary">
          {formatEur(correction.delta, "exact", correction.currency, true)}
        </div>
      </td>
      <td className="px-[4px] py-[13px] align-middle" />
    </tr>
  );
}
