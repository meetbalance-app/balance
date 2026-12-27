"use client";

import { Trash2 } from "lucide-react";

import { DateInput } from "@/components/ui/date-input";
import { MoneyInput } from "@/components/ui/money-input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { PanelSection } from "@/components/ui/side-panel";
import { stroke16 } from "@/lib/icon-stroke";
import { useT } from "@/lib/i18n/context";
import type { AccountRead, TransactionRead } from "@/lib/types";
import { formatNumberInput, parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";

/**
 * What a row typed by hand may say, editable (#1066), and the way to delete it (#1065).
 *
 * Owner's decision of 19 September 2026, form A: a MANUAL row — a `manual_` id on a manual account
 * — is fully the reader's, so its amount, date, account, counterparty and description can change
 * and the balance the entry moved follows on the server; a bank row keeps the bank's facts and
 * never shows this section. The five fields live in a draft the drawer owns, so the panel keeps
 * its one Save; Delete asks first, with the amount and the account in the question.
 */
export interface ManualRowDraft {
  amount: string;
  booking_date: string;
  account_id: string;
  counterparty_name: string;
  description: string;
}

export function isManualRow(transaction: TransactionRead, accounts: AccountRead[]): boolean {
  return (
    transaction.id.startsWith("manual_") &&
    accounts.some((account) => account.id === transaction.account_id && account.is_manual)
  );
}

export function draftOf(transaction: TransactionRead): ManualRowDraft {
  return {
    amount: formatNumberInput(transaction.amount),
    booking_date: transaction.booking_date,
    account_id: transaction.account_id ?? "",
    counterparty_name: transaction.counterparty_name ?? "",
    description: transaction.description ?? "",
  };
}

/** The fields that changed, in the shape the PATCH body takes; `null` when the amount is not a number. */
export function changesOf(
  transaction: TransactionRead,
  draft: ManualRowDraft,
): Partial<{
  amount: number;
  booking_date: string;
  account_id: string;
  counterparty_name: string | null;
  description: string | null;
}> | null {
  const amount = parseMoney(draft.amount, getActiveBcp47());
  if (amount === null || amount === 0) return null;
  const out: NonNullable<ReturnType<typeof changesOf>> = {};
  if (amount !== transaction.amount) out.amount = amount;
  if (draft.booking_date && draft.booking_date !== transaction.booking_date) {
    out.booking_date = draft.booking_date;
  }
  if (draft.account_id && draft.account_id !== transaction.account_id) {
    out.account_id = draft.account_id;
  }
  if (draft.counterparty_name.trim() !== (transaction.counterparty_name ?? "")) {
    out.counterparty_name = draft.counterparty_name.trim() || null;
  }
  if (draft.description.trim() !== (transaction.description ?? "")) {
    out.description = draft.description.trim() || null;
  }
  return out;
}

const FIELD =
  "w-full bg-bg-elevated border border-border rounded-input px-2 py-1.5 text-sm text-text-primary";
const LABEL = "block text-[11.5px] text-text-muted mb-1";

export function ManualRowFields({
  draft,
  onChange,
  accounts,
  onDelete,
  deleting,
}: {
  draft: ManualRowDraft;
  onChange: (next: ManualRowDraft) => void;
  accounts: AccountRead[];
  onDelete: () => void;
  deleting: boolean;
}) {
  const t = useT();
  const manualAccounts = accounts.filter((account) => account.is_manual);
  const set = (patch: Partial<ManualRowDraft>) => onChange({ ...draft, ...patch });
  return (
    <PanelSection label={t("txnDetail.manualSection")}>
      <p className="mb-3 text-[11.5px] leading-[1.45] text-text-muted">
        {t("txnDetail.manualHint")}
      </p>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className={LABEL} htmlFor="manual-row-amount">
            {t("transactions.manualAmount")}
          </label>
          <MoneyInput
            id="manual-row-amount"
            value={draft.amount}
            onValueChange={(raw) => set({ amount: raw })}
            className={`${FIELD} tabular`}
          />
          <p className="mt-0.5 text-[10.5px] text-text-muted">
            {t("transactions.manualAmountHint")}
          </p>
        </div>
        <div>
          <label className={LABEL} htmlFor="manual-row-date">
            {t("transactions.manualDate")}
          </label>
          <DateInput
            value={draft.booking_date}
            onChange={(value) => set({ booking_date: value })}
            aria-label={t("transactions.manualDate")}
            className={FIELD}
          />
        </div>
        <div className="col-span-2">
          <span className={LABEL}>{t("transactions.manualAccount")}</span>
          <Select
            value={draft.account_id || undefined}
            onValueChange={(value) => set({ account_id: value })}
          >
            <SelectTrigger
              className="h-8 w-full bg-bg-elevated text-sm"
              aria-label={t("transactions.manualAccount")}
            >
              <SelectValue placeholder={t("transactions.manualAccount")} />
            </SelectTrigger>
            <SelectContent>
              {manualAccounts.map((account) => (
                <SelectItem key={account.id} value={account.id}>
                  {account.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="col-span-2">
          <label className={LABEL} htmlFor="manual-row-counterparty">
            {t("transactions.manualCounterparty")}
          </label>
          <input
            id="manual-row-counterparty"
            type="text"
            value={draft.counterparty_name}
            onChange={(event) => set({ counterparty_name: event.target.value })}
            className={FIELD}
            maxLength={255}
          />
        </div>
        <div className="col-span-2">
          <label className={LABEL} htmlFor="manual-row-description">
            {t("transactions.manualDescription")}
          </label>
          <input
            id="manual-row-description"
            type="text"
            value={draft.description}
            onChange={(event) => set({ description: event.target.value })}
            className={FIELD}
            maxLength={500}
          />
        </div>
      </div>
      <div className="mt-3 flex justify-end">
        <button
          type="button"
          onClick={onDelete}
          disabled={deleting}
          className="flex items-center gap-[6px] rounded-pill px-[10px] py-[7px] text-[11.5px] text-text-muted transition-colors hover:text-danger disabled:opacity-[var(--disabled-opacity)]"
        >
          <Trash2 size={12} strokeWidth={stroke16(1.3)} />
          {t("txnDetail.deleteRow")}
        </button>
      </div>
    </PanelSection>
  );
}
