"use client";

import { useId, useState } from "react";
import { Tag, X } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { useAccounts, useCategories, useCreateManualTransaction } from "@/hooks/use-api";
import { DateInput } from "@/components/ui/date-input";
import { DialogShell, DialogHead } from "@/components/ui/dialog-shell";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { CategoryPickerButton } from "./category-picker";
import { cn } from "@/lib/utils";
import { MoneyInput } from "@/components/ui/money-input";
import { parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { todayIso } from "@/lib/dates";

type ManualKind = "income" | "expense" | "transfer";
const MANUAL_KINDS: ManualKind[] = ["expense", "income", "transfer"];

export function ManualTransactionDialog({ onClose }: { onClose: () => void }) {
  const t = useT();
  const titleId = useId();
  const { data: accounts } = useAccounts();
  const { data: categories } = useCategories();
  const create = useCreateManualTransaction();

  const manualAccounts = (accounts ?? []).filter((a) => a.is_manual);

  // THE LOCAL DAY. This read the date in UTC, so a transaction entered after midnight opened
  // with yesterday already filled in — on the one form where the date is the reader's own claim
  // about when something happened.
  const today = todayIso();
  const [accountId, setAccountId] = useState(manualAccounts[0]?.id ?? "");
  const [date, setDate] = useState(today);
  const [amount, setAmount] = useState("");
  const [description, setDescription] = useState("");
  const [counterpartyName, setCounterpartyName] = useState("");
  const [categoryId, setCategoryId] = useState("");
  /* THE KIND DECIDES THE SIGN (#1074, her F7): income is money in and expense money out whatever
     the reader typed, so the field no longer asks for a minus; a transfer keeps the typed sign
     (out of this account is negative) and is stored with the internal flag, so it is neither
     income nor spend anywhere the ledger is summed. Three pressed pills, the envelope detail's
     kind-chip form. */
  const [kind, setKind] = useState<ManualKind>("expense");
  const [notes, setNotes] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [tagInput, setTagInput] = useState("");
  const [error, setError] = useState<string | null>(null);

  function addTag() {
    const tag = tagInput.trim();
    if (tag && !tags.some((x) => x.toLowerCase() === tag.toLowerCase())) setTags([...tags, tag]);
    setTagInput("");
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const amt = parseMoney(amount, getActiveBcp47());
    if (!accountId) {
      setError(t("transactions.manualErrorAccount"));
      return;
    }
    if (!date) {
      setError(t("transactions.manualErrorDate"));
      return;
    }
    if (amt === null || amt === 0) {
      setError(t("transactions.manualErrorAmount"));
      return;
    }
    try {
      const pendingTag = tagInput.trim();
      await create.mutateAsync({
        account_id: accountId,
        booking_date: date,
        amount: amt,
        description: description || null,
        counterparty_name: counterpartyName || null,
        category_id: kind === "transfer" ? null : categoryId || null,
        kind,
        notes: notes.trim() || null,
        // A tag still in the field when Save is pressed counts: nobody types a word to lose it.
        tags: pendingTag && !tags.includes(pendingTag) ? [...tags, pendingTag] : tags,
      });
      onClose();
    } catch {
      setError(t("transactions.manualErrorSave"));
    }
  }

  return (
    // Category B: three inputs and a submit — a misclick beside it threw the lot away.
    <DialogShell onClose={onClose} labelledById={titleId} size="form" closeOnBackdrop={false}>
      <DialogHead className="flex items-center justify-between">
        <h2 id={titleId} className="text-base font-semibold">
          {t("transactions.addManualTitle")}
        </h2>
        <button
          onClick={onClose}
          aria-label={t("common.close")}
          className="p-1 rounded-input hover:bg-bg-elevated"
        >
          <X size={16} />
        </button>
      </DialogHead>

      <form onSubmit={submit} className="flex flex-col gap-3 px-[22px] pb-[20px] pt-[12px]">
        <div>
          <label className="block text-[11.5px] text-text-muted mb-1">
            {t("transactions.manualAccount")}
          </label>
          <Select
            value={accountId || undefined}
            onValueChange={setAccountId}
            disabled={manualAccounts.length === 0}
          >
            <SelectTrigger
              className="h-8 w-full bg-bg-elevated text-sm"
              aria-label={t("transactions.manualAccount")}
            >
              <SelectValue
                placeholder={
                  manualAccounts.length === 0
                    ? t("transactions.manualNoAccounts")
                    : t("transactions.manualAccount")
                }
              />
            </SelectTrigger>
            <SelectContent>
              {manualAccounts.map((a) => (
                <SelectItem key={a.id} value={a.id}>
                  {a.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div>
          <label className="block text-[11.5px] text-text-muted mb-1">
            {t("transactions.manualDate")}
          </label>
          <DateInput
            value={date}
            onChange={setDate}
            max={today}
            className="w-full bg-bg-elevated border border-border rounded-input px-2 py-1.5 text-sm"
          />
        </div>

        <div>
          <label className="block text-[11.5px] text-text-muted mb-1">
            {t("transactions.manualKind")}
          </label>
          <div
            className="flex flex-wrap gap-[5px]"
            role="group"
            aria-label={t("transactions.manualKind")}
          >
            {MANUAL_KINDS.map((option) => (
              <button
                key={option}
                type="button"
                aria-pressed={kind === option}
                onClick={() => setKind(option)}
                className={cn(
                  "rounded-pill border px-[8px] py-[3px] text-[10.5px] font-medium tracking-[.02em] transition-colors",
                  kind === option
                    ? "border-border-strong bg-bg-elevated text-text-primary"
                    : "border-border bg-transparent text-text-secondary hover:border-border-strong hover:text-text-primary",
                )}
              >
                {t(`transactions.manualKindOption.${option}`)}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label className="block text-[11.5px] text-text-muted mb-1">
            {t("transactions.manualAmount")}
          </label>
          <MoneyInput
            placeholder={kind === "transfer" ? "-12,50" : "12,50"}
            value={amount}
            onValueChange={setAmount}
            /* Body face, not the serif. R21's middle rung allows the serif at this size only
                where the figure lines up in a COLUMN; a field you type into lines up with
                nothing, and the serif's digit rhythm is what makes an amount you are editing
                harder to read back. */
            className="w-full bg-bg-elevated border border-border rounded-input px-2 py-1.5 text-sm tabular"
            required
          />
          <p className="text-[10.5px] text-text-muted mt-0.5">
            {kind === "transfer"
              ? t("transactions.manualAmountHintTransfer")
              : t("transactions.manualAmountHintKind")}
          </p>
        </div>

        <div>
          <label className="block text-[11.5px] text-text-muted mb-1">
            {t("transactions.manualDescription")}
          </label>
          <input
            type="text"
            maxLength={500}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className="w-full bg-bg-elevated border border-border rounded-input px-2 py-1.5 text-sm"
          />
        </div>

        <div>
          <label className="block text-[11.5px] text-text-muted mb-1">
            {t("transactions.manualCounterparty")}
          </label>
          <input
            type="text"
            maxLength={255}
            value={counterpartyName}
            onChange={(e) => setCounterpartyName(e.target.value)}
            className="w-full bg-bg-elevated border border-border rounded-input px-2 py-1.5 text-sm"
          />
        </div>

        {/* A transfer has no category to choose: it is filed under the internal one, the way the
            matcher files the pairs it finds. */}
        {kind !== "transfer" && (
          <div>
            <label className="block text-[11.5px] text-text-muted mb-1">
              {t("transactions.manualCategory")}
            </label>
            {/* HER C2 (#1388). "No category" is an answer both ways: the empty trigger reads it,
                and once a category is chosen the picker's own row above the list hands it back.
                It read "— Automatic —" until the owner's answer of 24 September 2026, over a
                server that then locked the row in Uncategorised; without a category the engine
                files the row now, like every other one. */}
            <CategoryPickerButton
              categories={categories ?? []}
              value={categoryId}
              onChange={setCategoryId}
              placeholder={t("categorize.pickerNoCategory")}
              noneLabel={t("categorize.pickerNoCategory")}
              className="flex h-8 w-full items-center justify-between gap-2 rounded-input border border-border bg-bg-elevated px-3 text-sm text-text-primary outline-none transition-colors hover:border-border-strong focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]"
            />
          </div>
        )}

        {/* NOTES AND TAGS IN THE SAME FORM (#1074) — the detail panel's own two fields, so what
            the reader writes here is what they would have added afterwards, once. */}
        <div>
          <label className="block text-[11.5px] text-text-muted mb-1">
            {t("transactions.detailSectionNotes")}
          </label>
          <textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            rows={2}
            maxLength={2000}
            placeholder={t("txnDetail.notesPlaceholder")}
            className="min-h-[44px] w-full resize-none rounded-input border border-border bg-bg-elevated px-2 py-1.5 text-sm"
          />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {tags.map((tag) => (
              <span
                key={tag}
                className="inline-flex h-7 items-center gap-1 rounded-pill bg-accent-soft px-2.5 text-[11.5px] font-medium text-accent"
              >
                <Tag size={10} />
                {tag}
                <button
                  type="button"
                  onClick={() => setTags(tags.filter((x) => x !== tag))}
                  className="transition-colors hover:text-text-primary"
                  aria-label={t("common.delete")}
                >
                  <X size={11} />
                </button>
              </span>
            ))}
            <input
              value={tagInput}
              onChange={(e) => setTagInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === ",") {
                  e.preventDefault();
                  addTag();
                }
              }}
              onBlur={addTag}
              placeholder={t("txnDetail.tagPlaceholder")}
              aria-label={t("txnDetail.tagPlaceholder")}
              className="h-7 min-w-[120px] flex-1 rounded-input border border-border bg-bg-elevated px-2 text-[11.5px]"
            />
          </div>
        </div>

        {error && <p className="state-error">{error}</p>}

        <div className="flex gap-2 justify-end pt-1">
          <button type="button" onClick={onClose} className="btn-ghost">
            {t("common.cancel")}
          </button>
          <button
            type="submit"
            disabled={create.isPending || manualAccounts.length === 0}
            className="btn-primary disabled:opacity-[var(--disabled-opacity)]"
          >
            {create.isPending ? t("common.saving") : t("common.save")}
          </button>
        </div>
      </form>
    </DialogShell>
  );
}
