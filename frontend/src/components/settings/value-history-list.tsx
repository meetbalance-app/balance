"use client";

import { useId, useState } from "react";
import { Check, Pencil, Trash2, X } from "lucide-react";

import { DateInput } from "@/components/ui/date-input";
import { useConfirm } from "@/components/ui/confirm-dialog";
import {
  useDeleteAssetValuation,
  useDeleteInvestmentSnapshot,
  useUpdateAssetValuation,
  useUpdateInvestmentSnapshot,
} from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { cn, formatEur } from "@/lib/utils";
import { formatNumberInput, parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";

/** One dated observation as the two panels hold it: an asset's valuation or a holding's snapshot. */
export interface ValueHistoryRow {
  id: string;
  /** ISO day the value applies to. */
  date: string;
  value: number | null;
  /** Where the value came from — `manual`, `upo_import` — the existing column, shown as a micro-label. */
  source: string;
}

/** The source in the reader's language where a sentence exists; the raw code otherwise. */
function sourceLabel(t: ReturnType<typeof useT>, source: string): string {
  const key = `settings.valueHistory.source.${source}`;
  const rendered = t(key as never);
  return rendered === key ? source : rendered;
}

/**
 * A VALUE HISTORY THAT CAN BE CORRECTED — #1089 (F71), the owner's decision of 20 September 2026
 * (A): edit and delete one observation, show the existing `source` as its origin; no free note,
 * no migration.
 *
 * One list for the assets panel and the investments panel, because the two rows were the same
 * row already: a date, a figure, and the difference from the one before it. What is new is a
 * pencil and a cross at the row's end — the shapes the asset row above these lists already carries
 * — and, on press, the row turns into its own two fields with a check and a cross, the way the
 * rules screen turns a row into its form. The source stands as a micro-label under the date only
 * when it says something a reader cannot assume: a hand-typed row says nothing, an imported one
 * says where it was imported from.
 *
 * The delete keeps a dialog (R14: the rest of the history cannot be recomputed, so the undo the
 * rule prefers does not exist), and the dialog says which date leaves.
 */
export function ValueHistoryList({
  kind,
  itemId,
  rows,
  currency,
}: {
  /** Whose history: an asset's valuations or a holding's snapshots — the writes differ by route. */
  kind: "asset" | "investment";
  itemId: string;
  /** Newest first, as both endpoints order them. */
  rows: ValueHistoryRow[];
  /** The item's own currency, the one every observation is stored in — never the base (#2144). */
  currency: string;
}) {
  const t = useT();
  const confirm = useConfirm();
  /* THE WRITES LIVE HERE, not in the two panels that mount this list: those two files are on the
     money guard, and a hook they would only pass through is one hunk less on a guarded file. All
     four are called (hooks are unconditional); the kind picks the pair that writes. */
  const updateValuation = useUpdateAssetValuation();
  const deleteValuation = useDeleteAssetValuation();
  const updateSnapshot = useUpdateInvestmentSnapshot();
  const deleteSnapshot = useDeleteInvestmentSnapshot();
  const busy =
    updateValuation.isPending ||
    deleteValuation.isPending ||
    updateSnapshot.isPending ||
    deleteSnapshot.isPending;
  const onUpdate = (row: ValueHistoryRow, next: { date?: string; value?: number }) =>
    kind === "asset"
      ? updateValuation.mutateAsync({
          id: itemId,
          valuationId: row.id,
          body: { as_of: next.date, value: next.value },
        })
      : updateSnapshot.mutateAsync({
          id: itemId,
          snapshotId: row.id,
          body: { snapshot_date: next.date, value: next.value },
        });
  const onDelete = (row: ValueHistoryRow) =>
    kind === "asset"
      ? deleteValuation.mutateAsync({ id: itemId, valuationId: row.id })
      : deleteSnapshot.mutateAsync({ id: itemId, snapshotId: row.id });
  const [editing, setEditing] = useState<string | null>(null);
  const [dateDraft, setDateDraft] = useState("");
  const [valueDraft, setValueDraft] = useState("");
  const [failed, setFailed] = useState<string | null>(null);
  // Her answer B1 of 24 September 2026: a value that cannot be read is refused under the field.
  const [refused, setRefused] = useState<string | null>(null);
  const refusalId = useId();

  function startEdit(row: ValueHistoryRow) {
    setEditing(row.id);
    setDateDraft(row.date);
    setValueDraft(formatNumberInput(row.value));
    setFailed(null);
    setRefused(null);
  }

  async function save(row: ValueHistoryRow) {
    const parsed = parseMoney(valueDraft, getActiveBcp47());
    // Unreadable: the row stays open with what was typed, and says why instead of doing nothing.
    if (parsed === null) {
      setRefused("common.amountUnreadable");
      return;
    }
    if (parsed < 0) {
      setRefused("common.valueNegative");
      return;
    }
    if (!dateDraft) return;
    const next: { date?: string; value?: number } = {};
    if (dateDraft !== row.date) next.date = dateDraft;
    if (parsed !== row.value) next.value = parsed;
    if (Object.keys(next).length === 0) {
      setEditing(null);
      return;
    }
    try {
      await onUpdate(row, next);
      setEditing(null);
    } catch {
      /* A date another observation holds, or a write that failed: the row stays open and says so. */
      setFailed(row.id);
    }
  }

  async function remove(row: ValueHistoryRow) {
    const ok = await confirm({
      title: t("settings.valueHistory.deleteTitle"),
      message: t("settings.valueHistory.deleteMessage", { date: row.date }),
      confirmLabel: t("common.delete"),
      tone: "danger",
    });
    if (!ok) return;
    await onDelete(row);
  }

  return (
    <ul className="mt-3 space-y-1" data-value-history="">
      {rows.map((row, i) => {
        const older = rows[i + 1]; // newest-first
        const delta =
          older && row.value !== null && older.value !== null ? row.value - older.value : null;
        const isEditing = editing === row.id;
        return (
          <li
            key={row.id}
            data-value-history-row={row.id}
            className="flex items-center justify-between gap-3 text-sm tabular-nums"
          >
            {isEditing ? (
              <>
                <DateInput
                  value={dateDraft}
                  onChange={setDateDraft}
                  className="h-7 rounded-input border border-border bg-bg-elevated px-2 text-[13px]"
                />
                <span className="flex items-center gap-2">
                  <span className="flex flex-col items-end">
                    <input
                      inputMode="decimal"
                      value={valueDraft}
                      onChange={(e) => {
                        setValueDraft(e.target.value);
                        setRefused(null);
                      }}
                      aria-label={t("settings.valueHistory.valueLabel")}
                      aria-invalid={refused ? true : undefined}
                      aria-describedby={refused ? refusalId : undefined}
                      className={cn(
                        "h-7 w-[120px] rounded-input border border-border bg-bg-elevated px-2 text-right text-[13px] tabular",
                        refused && REFUSED_RING,
                      )}
                    />
                    {refused && <FieldRefusal id={refusalId}>{t(refused)}</FieldRefusal>}
                  </span>
                  {failed === row.id && (
                    <span className="text-[10.5px] text-danger">
                      {t("settings.valueHistory.failed")}
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => void save(row)}
                    disabled={busy}
                    aria-label={t("common.save")}
                    title={t("common.save")}
                    className="text-text-muted transition-colors hover:text-text-primary"
                  >
                    <Check size={13} strokeWidth={1.95} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditing(null)}
                    aria-label={t("common.cancel")}
                    title={t("common.cancel")}
                    className="text-text-muted transition-colors hover:text-text-primary"
                  >
                    <X size={13} strokeWidth={1.95} />
                  </button>
                </span>
              </>
            ) : (
              <>
                <span className="flex min-w-0 flex-col">
                  <span className="text-text-muted">{row.date}</span>
                  {row.source !== "manual" && (
                    <span className="label-micro-9 text-text-subtle" data-value-source={row.source}>
                      {sourceLabel(t, row.source)}
                    </span>
                  )}
                </span>
                <span className="flex items-center gap-2">
                  {/* The whole amount, as the list around it prints (her A12), and the delta
                      beside it the same, so the line has one notation. */}
                  <span className="text-text-primary">{formatEur(row.value, "sum", currency)}</span>
                  {delta != null && delta !== 0 && (
                    <span
                      className={cn("text-xs tabular", delta > 0 ? "text-income" : "text-expense")}
                    >
                      {delta > 0 ? "+" : "−"}
                      {formatEur(Math.abs(delta), "sum", currency)}
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => startEdit(row)}
                    disabled={busy}
                    aria-label={t("settings.valueHistory.edit")}
                    title={t("settings.valueHistory.edit")}
                    className="text-text-muted transition-colors hover:text-text-primary"
                  >
                    <Pencil size={13} strokeWidth={1.95} />
                  </button>
                  <button
                    type="button"
                    onClick={() => void remove(row)}
                    disabled={busy}
                    aria-label={t("settings.valueHistory.deleteTitle")}
                    title={t("settings.valueHistory.deleteTitle")}
                    className="text-text-muted transition-colors hover:text-text-primary"
                  >
                    <Trash2 size={13} strokeWidth={1.95} />
                  </button>
                </span>
              </>
            )}
          </li>
        );
      })}
    </ul>
  );
}
