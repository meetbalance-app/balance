"use client";

import { useRef, useState } from "react";
import { FileText } from "lucide-react";
import { DateOrderQuestion } from "@/components/dashboard/import-date-order-question";
import { IMPORT_ACCEPT_ATTR } from "@/components/dashboard/import-file-support";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n/context";
import type { AccountRead, DateOrder, SourceKeyPlan } from "@/lib/types";

interface Props {
  accounts: AccountRead[];
}

/**
 * OLD IMPORTS RECOGNISED, AT THE DUPLICATES SCREEN (#1546; the owner's decision of 25 September
 * 2026: nobody runs a script). Rows imported before the re-import key existed carry none, so
 * importing that statement again shows its lines as possible duplicates instead of "Already
 * imported". The reader picks the account and gives the original file; the server says first what
 * it would do (how many rows take the key of their line, how many day-and-amount groups it leaves
 * alone) and writes only on the second press. The rules are the script's, because the code is:
 * nothing added, nothing a row says changed, a group whose counts disagree refused.
 *
 * In the band form this screen already has (the double-import notice), closed to one line until it
 * is asked for: most ledgers never need it.
 *
 * A CSV whose dates read two ways (09/10/2026) is asked about as the import preview asks (#1866):
 * the plan says how it read them, the reader's answer asks for the plan again in that order, and
 * the write reads the file in the order the plan did. Where nothing decided, nothing is written
 * until the reader answers.
 */
export function OldImportKeys({ accounts }: Props) {
  const t = useT();
  const fileRef = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [accountId, setAccountId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [plan, setPlan] = useState<SourceKeyPlan | null>(null);
  const [written, setWritten] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  /* A new account or a new file is a new question: what was counted for the old one goes. */
  function startOver() {
    setPlan(null);
    setWritten(null);
    setFailed(null);
  }

  async function check(dateOrder?: DateOrder) {
    if (!file || !accountId) return;
    setBusy(true);
    startOver();
    try {
      setPlan(await api.transactions.planSourceKeys(file, accountId, dateOrder));
    } catch {
      setFailed(t("import.fileError"));
    } finally {
      setBusy(false);
    }
  }

  async function write() {
    if (!file || !accountId) return;
    setBusy(true);
    setFailed(null);
    try {
      const done = await api.transactions.writeSourceKeys(
        file,
        accountId,
        plan?.date_reading?.order,
      );
      setPlan(null);
      setWritten(done.written);
    } catch {
      setFailed(t("common.actionFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="flex items-start gap-[9px] rounded-[11px] bg-bg-elevated px-[13px] py-[11px]"
      data-testid="old-import-keys"
    >
      <FileText size={13} aria-hidden className="mt-[2px] flex-none text-text-muted" />
      <div className="min-w-0 flex-1 space-y-[8px] text-[11.5px] leading-[1.5] text-text-secondary">
        {!open ? (
          <p>
            {t("transactions.oldImportQuestion")}{" "}
            <button
              type="button"
              onClick={() => setOpen(true)}
              className="font-semibold text-text-primary underline-offset-2 hover:underline"
            >
              {t("transactions.oldImportOpen")}
            </button>
          </p>
        ) : (
          <>
            <p>{t("transactions.oldImportWhat")}</p>
            <div className="flex flex-wrap items-center gap-[8px]">
              <Select
                value={accountId || undefined}
                onValueChange={(value) => {
                  setAccountId(value);
                  startOver();
                }}
              >
                <SelectTrigger
                  className="h-8 w-[200px] bg-bg-surface text-[11.5px]"
                  aria-label={t("transactions.oldImportAccount")}
                >
                  <SelectValue placeholder={t("transactions.oldImportAccount")} />
                </SelectTrigger>
                <SelectContent>
                  {accounts.map((account) => (
                    <SelectItem key={account.id} value={account.id}>
                      {account.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <input
                ref={fileRef}
                type="file"
                accept={IMPORT_ACCEPT_ATTR}
                className="hidden"
                aria-label={t("transactions.oldImportFile")}
                onChange={(e) => {
                  setFile(e.target.files?.[0] ?? null);
                  startOver();
                }}
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="max-w-[220px] truncate rounded-full border border-border-strong bg-bg-surface px-[12px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:text-text-primary"
              >
                {file ? file.name : t("transactions.oldImportFile")}
              </button>
              <button
                type="button"
                onClick={() => void check()}
                disabled={busy || !file || !accountId}
                className="rounded-full bg-text-primary px-[12px] py-[5px] text-[11.5px] text-on-accent transition-opacity disabled:opacity-[var(--disabled-opacity)]"
              >
                {t("transactions.oldImportCheck")}
              </button>
            </div>
            {plan?.date_reading && (
              <DateOrderQuestion
                reading={plan.date_reading}
                onChoose={(order) => void check(order)}
                unansweredKey="transactions.oldImportDateOrderUnanswered"
              />
            )}
            {plan && (
              <div className="space-y-[4px]" data-testid="old-import-plan">
                <p className={plan.rows_to_key > 0 ? "text-text-primary" : undefined}>
                  {plan.rows_to_key > 0
                    ? t("transactions.oldImportPlanRows", { count: plan.rows_to_key })
                    : t("transactions.oldImportNothing")}
                </p>
                {plan.groups_refused > 0 && (
                  <p>{t("transactions.oldImportPlanRefused", { count: plan.groups_refused })}</p>
                )}
                {plan.groups_already_keyed > 0 && (
                  <p>
                    {t("transactions.oldImportPlanKeyed", { count: plan.groups_already_keyed })}
                  </p>
                )}
                {plan.rows_to_key > 0 && plan.date_reading?.decided_by !== "none" && (
                  <button
                    type="button"
                    onClick={() => void write()}
                    disabled={busy}
                    className="rounded-full bg-text-primary px-[12px] py-[5px] text-[11.5px] text-on-accent transition-opacity disabled:opacity-[var(--disabled-opacity)]"
                  >
                    {t("transactions.oldImportConfirm", { count: plan.rows_to_key })}
                  </button>
                )}
              </div>
            )}
            {written !== null && (
              <p role="status" className="text-text-primary">
                {t("transactions.oldImportDone", { count: written })}
              </p>
            )}
            {failed && (
              <p role="alert" className="text-danger">
                {failed}
              </p>
            )}
          </>
        )}
      </div>
    </div>
  );
}
