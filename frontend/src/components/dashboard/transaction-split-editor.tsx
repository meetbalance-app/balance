"use client";

import { useState } from "react";
import { Loader2, Plus, Save, Split, X } from "lucide-react";

import { CategoryPickerButton } from "./category-picker";
import { useCategories } from "@/hooks/queries/categories";
import { useT } from "@/lib/i18n/context";
import { cn, formatEur } from "@/lib/utils";
import type { TransactionSplit } from "@/lib/types";
import { MoneyInput } from "@/components/ui/money-input";
import { formatNumberInput, parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { amountOf, minorOf, sumAmounts } from "@/lib/money";

/** The grid a part is saved on: its currency's (#1906); a code the core cannot read at XXX's. */
function gridOf(currency: string): string {
  const code = currency.toUpperCase();
  return /^[A-Z]{3}$/.test(code) ? code : "XXX";
}

/**
 * ON THE GRID OF THE TRANSACTION'S CURRENCY (#1906): cents for the euro, whole yen, fils for the
 * dinar, rounded once, half away from zero, through the money core (#1850); NaN for no figure.
 */
function onGrid(value: number, code: string): number {
  const minor = minorOf(value, code);
  return minor === null ? Number.NaN : amountOf(minor);
}

function normalize(parts: TransactionSplit[], code: string): string {
  return JSON.stringify(
    parts.map((part) => ({
      c: part.category_id,
      a: onGrid(Number(part.amount) || 0, code),
      n: part.note?.trim() ? part.note.trim() : null,
    })),
  );
}

/** A part as the editor holds it: the amount is what the reader typed, kept as typed (#1641). */
type DraftPart = Omit<TransactionSplit, "amount"> & { amount: string };

interface TransactionSplitEditorProps {
  /** The parent transaction amount (native currency, signed). */
  amount: number;
  currency: string;
  initialSplits: TransactionSplit[];
  saving: boolean;
  /** Persist the split set. Pass `[]` to clear the transaction's splits. */
  onSave: (splits: TransactionSplit[]) => void;
}

/**
 * Divide one transaction across multiple categories (feature F8). Validated client-side
 * to mirror the PATCH `/transactions/{id}` endpoint's `_validate_splits`: each part
 * non-zero, the same sign as the parent, and the parts summing to the parent amount
 * exactly. Persisting `[]` clears the splits. Mount with `key={transaction.id}` so
 * switching transactions resets the local draft.
 */
export function TransactionSplitEditor({
  amount,
  currency,
  initialSplits,
  saving,
  onSave,
}: TransactionSplitEditorProps) {
  const t = useT();
  const { data: categories } = useCategories();
  // THE TEXT, NOT THE FIGURE (#1641). A part held its figure and its field was drawn again from
  // it on every keystroke, so a separator vanished as it was typed: "1." came back as "1". The
  // field keeps what was typed and `parseMoney` reads it below, for the sums and at save, as every
  // other amount field does; a stored figure goes in through `formatNumberInput`.
  const [splits, setSplits] = useState<DraftPart[]>(() =>
    initialSplits.map((part) => ({ ...part, amount: formatNumberInput(part.amount) })),
  );
  const grid = gridOf(currency);
  /* What each part's text reads as, ON THE GRID IT IS SAVED ON: NaN where it reads as no figure,
     which `partInvalid` refuses. The sum, the balance and the zero check read these same figures,
     so what the editor calls balanced is what the server receives: added as typed and rounded
     only at save, two yen parts of -600.5 balanced a payment of -1201 and went out as -1200. */
  const parts: TransactionSplit[] = splits.map((part) => ({
    ...part,
    amount: onGrid(parseMoney(part.amount, getActiveBcp47()) ?? Number.NaN, grid),
  }));

  const total =
    sumAmounts(
      parts.map((part) => Number(part.amount) || 0),
      grid,
    ) ?? 0;
  // In whole minor units, as the server compares (#1850): a dinar split a fil short is not balanced.
  const remainder = sumAmounts([onGrid(amount, grid), -total], grid) ?? Number.NaN;
  const balanced = remainder === 0;
  const dirty = normalize(parts, grid) !== normalize(initialSplits, grid);

  const partInvalid = (part: TransactionSplit) =>
    !part.category_id ||
    !Number.isFinite(part.amount) ||
    part.amount === 0 ||
    (amount !== 0 && part.amount > 0 !== amount > 0);
  const invalid = splits.length > 0 && (parts.some(partInvalid) || !balanced);

  const addPart = () =>
    setSplits([
      ...splits,
      { category_id: "", amount: formatNumberInput(remainder || 0), note: "" },
    ]);
  const updatePart = (index: number, changes: Partial<DraftPart>) =>
    setSplits(splits.map((part, i) => (i === index ? { ...part, ...changes } : part)));
  const removePart = (index: number) => setSplits(splits.filter((_, i) => i !== index));

  const handleSave = () => {
    if (invalid) return;
    onSave(
      parts.length
        ? parts.map((part) => ({
            category_id: part.category_id,
            amount: part.amount,
            note: part.note?.trim() ? part.note.trim() : null,
          }))
        : [],
    );
  };

  return (
    <section className="rounded-card border border-border bg-[color:rgb(var(--c-card-bg))] p-4 sm:p-5">
      <div className="mb-3 flex items-center justify-between">
        <p className="mb-0 flex items-center gap-1.5 label-micro">
          <Split size={12} />
          {t("txnDetail.splitTitle")}
        </p>
        <button
          type="button"
          onClick={addPart}
          className="inline-flex items-center gap-1 text-[11.5px] font-medium text-accent transition-colors hover:text-accent/80"
        >
          <Plus size={12} />
          {t("txnDetail.splitAddPart")}
        </button>
      </div>

      {splits.length === 0 ? (
        /* C4 · THE AMOUNT, AND WHERE YOU STAND. "The parts must add up to the total amount" is a
          rule the reader cannot check against anything; naming the figure makes it arithmetic
          they can do, and saying "not split yet" first tells them which of the two states this
          is. */
        <p className="text-[13px] text-text-muted">
          {t("txnDetail.splitEmptyHint", {
            // SIGNED, not absolute: this figure is the sum the parts have to reach, and for an
            // expense that sum is negative. Stripping the minus would ask the reader to add up to
            // a number that does not exist on their statement (and colour cannot carry a sign —
            // check-amount-sign).
            amount: formatEur(amount, "exact", currency),
          })}
        </p>
      ) : (
        <div className="space-y-2">
          {splits.map((part, index) => (
            <div key={index} className="flex flex-wrap items-center gap-2">
              <div className="min-w-[150px] flex-1">
                {/* HER C2 (#1388). The drawer this editor stands in chooses the transaction's
                  own category with it, and a part was chosen from a second, plainer list. The
                  picker leaves archived categories out itself, as the filter here did. */}
                <CategoryPickerButton
                  categories={categories ?? []}
                  value={part.category_id}
                  onChange={(id) => updatePart(index, { category_id: id })}
                  placeholder={t("txnDetail.splitChooseCategory")}
                  className="flex h-9 w-full items-center justify-between gap-2 rounded-input border border-border bg-bg-elevated px-3 text-[13px] text-text-primary outline-none transition-colors hover:border-border-strong focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]"
                />
              </div>
              {/* THE RAW STRING, not a parsed number per keystroke (#574, #1641). `parseFloat` on
                every character turned a half-typed "12," into NaN, and a comma never survived at
                all; drawn again from `parseMoney`'s figure, a point or a comma vanished as typed. */}
              <MoneyInput
                value={part.amount}
                onValueChange={(raw) => updatePart(index, { amount: raw })}
                aria-label={t("txnDetail.splitAmountLabel")}
                className="h-9 w-24 rounded-input border border-border bg-bg-elevated px-2.5 text-[13px] text-text-primary transition-colors focus:border-accent"
              />
              <input
                value={part.note ?? ""}
                onChange={(event) => updatePart(index, { note: event.target.value })}
                placeholder={t("txnDetail.splitNotePlaceholder")}
                maxLength={255}
                className="h-9 min-w-[100px] flex-1 rounded-input border border-border bg-bg-elevated px-2.5 text-[13px] text-text-primary transition-colors focus:border-accent"
              />
              <button
                type="button"
                onClick={() => removePart(index)}
                aria-label={t("common.delete")}
                className="text-text-muted transition-colors hover:text-expense"
              >
                <X size={14} />
              </button>
            </div>
          ))}
        </div>
      )}

      {(splits.length > 0 || dirty) && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          {splits.length > 0 ? (
            <span
              className={cn("text-[11.5px] font-medium", balanced ? "text-income" : "text-expense")}
            >
              {balanced
                ? t("txnDetail.splitBalanced")
                : t("txnDetail.splitRemaining", {
                    amount: formatEur(remainder, "exact", currency),
                  })}
            </span>
          ) : (
            <span className="text-[11.5px] text-text-muted">{t("txnDetail.splitClearedHint")}</span>
          )}
          <button
            type="button"
            onClick={handleSave}
            disabled={!dirty || invalid || saving}
            className="inline-flex h-8 items-center justify-center gap-1.5 rounded-input bg-accent px-3 text-sm font-medium text-bg-surface transition-colors hover:bg-accent/90 disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
          >
            {saving ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />}
            {t("common.save")}
          </button>
        </div>
      )}
    </section>
  );
}
