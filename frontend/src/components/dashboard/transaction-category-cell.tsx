"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import { ArrowLeftRight, Pencil, Sparkles, BookOpen, Cpu, RotateCcw } from "lucide-react";
import {
  useArchivedCategories,
  useCategories,
  useCategoryName,
  useCategorySuggest,
  useCategoryUsage,
  usePatchTransaction,
} from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { CategoryCommandPicker, rememberRecent } from "./category-command-picker";
import { stroke16 } from "@/lib/icon-stroke";
import { categoryMarkColor } from "@/lib/category-family";
import { getCategoryIcon } from "@/lib/category-icons";
import { formatCategoryLabelWithParent } from "@/lib/category-labels";
import type { TransactionRead } from "@/lib/types";

/** A row may not be moved INTO these: one is the absence of a category, the other is a
 *  machine state the transfer matcher owns. */
const CELL_EXCLUDED = ["cat_internal", "cat_uncategorized"] as const;

export function CategoryCell({ transaction }: { transaction: TransactionRead }) {
  const t = useT();

  // Derive a small icon + tooltip describing how the category was determined.
  function SourceHint() {
    if (transaction.is_manual_override) {
      return (
        <span title={t("transactions.sourceManual")} className="flex-shrink-0 text-text-muted">
          <Pencil size={9} strokeWidth={2.5} />
        </span>
      );
    }
    const src = transaction.categorization_source;
    if (src === "rule") {
      return (
        <span title={t("transactions.sourceRule")} className="flex-shrink-0 text-text-muted">
          <BookOpen size={9} strokeWidth={2.5} />
        </span>
      );
    }
    if (src === "ml" || src === "memory") {
      /* No percentage (#1313). Since #1326 the model files no row on its own, so `ml` is left
         only on rows filed before then, and a confidence on them describes a step that no longer
         decides anything. The mark says who filed the row, not how sure a retired step was. */
      return (
        <span title={t("transactions.sourceML")} className="flex-shrink-0 text-accent/70">
          <Sparkles size={9} strokeWidth={2.5} />
        </span>
      );
    }
    // `description` files on its own too (one of #1310's trusted steps) and had no mark at all.
    // `mcc` and `ob_hint` are stages the engine no longer runs, but a row they filed keeps that
    // source until the next Re-sort, so it keeps its mark.
    if (
      src === "dictionary" ||
      src === "description" ||
      src === "txn_code" ||
      src === "mcc" ||
      src === "ob_hint"
    ) {
      return (
        <span title={t("transactions.sourceAuto")} className="flex-shrink-0 text-text-muted">
          <Cpu size={9} strokeWidth={2.5} />
        </span>
      );
    }
    return null;
  }
  const catName = useCategoryName();
  // An answer that is not a list is no categories (#1792); the table says so above the rows.
  const { data: answered } = useCategories();
  const categories = Array.isArray(answered) ? answered : undefined;
  const { mutate } = usePatchTransaction();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const isInternalTransfer =
    transaction.is_internal_transfer || transaction.category_id === "cat_internal";

  /* THE AMOUNT GOES WITH THE QUESTION. This row had it and asked without it, so the memory could
     answer "Overige inkomsten" at confidence 1.0 for a payment out — which is what it did on
     GREEN SOLUTIONS UNLIMITED and DWR Notarissen. The endpoint drops a proposal that contradicts
     the direction; it cannot do that for a caller that does not say which direction it is. */
  const { data: suggestion } = useCategorySuggest(
    transaction.counterparty_iban,
    transaction.counterparty_name,
    open,
    transaction.amount,
  );

  /* A ROW KEEPS AN ARCHIVED CATEGORY (#2825, TXN-7): Delete archives, "those filed under it keep
     it", and every total still counts it there, so the cell names it from the archived list when
     the active one does not hold it (asked only then), rather than drawing "-". The picker below
     stays active-only. */
  const missing =
    categories !== undefined &&
    !!transaction.category_id &&
    !categories.some((c) => c.id === transaction.category_id);
  const { data: archivedAnswer } = useArchivedCategories(missing);
  const archived = Array.isArray(archivedAnswer) ? archivedAnswer : undefined;
  const current =
    categories?.find((c) => c.id === transaction.category_id) ??
    archived?.find((c) => c.id === transaction.category_id);
  const categoryById = useMemo(
    () =>
      new Map(
        [...(categories ?? []), ...(archived ?? [])].map((category) => [category.id, category]),
      ),
    [categories, archived],
  );
  const categoryLabel = useCallback(
    (category: { id: string; name: string; parent_id?: string | null }) =>
      formatCategoryLabelWithParent(category, categoryById, catName),
    [categoryById, catName],
  );

  /* A manual pick files this row and nothing else asks afterwards (#1313): the inline rule prompt
     that followed it is gone, and asking about a counterparty is the question screen's job. The
     PATCH still teaches the memory, so the counterparty's other rows follow. */
  const applyCategory = useCallback(
    (categoryId: string) => {
      setOpen(false);
      /* A SPLIT ROW IS FILED WHOLE FROM THE LIST (#2825, TXN-14): every figure follows its parts,
         and this cell never shows them, so a category set beside them moved none of the money.
         The parts go with the same request; the same category changes nothing. */
      const refiled = !!transaction.splits?.length && categoryId !== transaction.category_id;
      mutate({
        id: transaction.id,
        body: refiled ? { category_id: categoryId, splits: [] } : { category_id: categoryId },
      });
    },
    [mutate, transaction.id, transaction.splits, transaction.category_id],
  );

  // Restore the engine's frozen auto-category and clear the manual override.
  const resetToDefault = useCallback(() => {
    mutate({ id: transaction.id, body: { reset_to_default: true } });
    setOpen(false);
  }, [mutate, transaction.id]);

  // Every hand-filed row can be handed back to the engine. The label names no category (#1971):
  // the engine decides the row afresh through the cut, so the remembered default is not what the
  // reset files, and an answer outside the cut leaves the row a question.
  const canReset = transaction.is_manual_override === true;

  /* The engine's guess for THIS counterparty. It is passed to the picker rather than sorted in
     here: a guess about the row in front of you outranks a tally about everything, and where that
     rule lives is the picker's business. */
  const suggestedId = suggestion?.category_id ?? undefined;
  /* One call when the panel opens, never per keystroke — the same rule the drawer's picker follows. */
  const { data: counts } = useCategoryUsage(open);

  if (isInternalTransfer) {
    return (
      <span className="inline-flex max-w-full items-center gap-[6px] whitespace-nowrap text-[13px] text-text-secondary">
        <ArrowLeftRight
          size={11}
          strokeWidth={stroke16(1.3)}
          className="flex-shrink-0 text-text-muted"
        />
        <span className="truncate">{t("transactions.internalTransfer")}</span>
      </span>
    );
  }

  /* THE FAMILY, her zending of 14 September 2026: the one colour a category carries beside its
     name, a child taking its parent's. A row without a category takes the neutral now — it used
     to hash the muted ink onto one of the four ladder tones, so "no category" wore a colour. */
  const color = categoryMarkColor(current);
  const CurrentIcon = getCategoryIcon(current?.icon);

  return (
    <div ref={containerRef} className="w-full max-w-full">
      {/* HER C2, HERE TOO — the same component the drawer opens, on the owner's
        ruling of 11 August. What stood here was a fourth category picker: sixty-eight rows in a
        hand-portalled list with its own outside-click handling, its own animation and no search
        field at all, so choosing a category on a row meant reading the whole list every time.
        Everything this surface genuinely needs beyond the shared picker is passed IN rather than
        forked: the engine's guess for this counterparty (badged, and first), "hand it back to the
        engine" above the list, and the two system categories a row may not be moved to. */}
      <Popover open={open} onOpenChange={setOpen}>
        {/* THE WHOLE CELL IS THE TARGET — the owner's finding of 12 September 2026, *"er gebeurt
          niks meer als je klikt op de categorie bij een transactieregel"*, and it was measured
          before it was believed: on the running board the cell is 270px wide and this trigger drew
          57. The other 213 were not "the row opens instead" — the cell above stops propagation to
          protect this control, so a click anywhere but on the label itself hit that shield and
          died there. Three quarters of the category column did nothing at all, and a row with no
          category yet — the rows that most need this picker — offered a dash and an icon to aim at.
          `w-full` with a negative margin swallowing its own padding makes the cell's whole content
          box the button without moving a pixel of what is drawn. */}
        <PopoverTrigger
          onClick={(e) => e.stopPropagation()}
          aria-label={t("transactions.changeCategory", {
            name: catName(current?.id ?? "", current?.name ?? t("transactions.noCategory")),
          })}
          className="-my-[9px] flex w-full max-w-full items-center gap-[6px] whitespace-nowrap py-[9px] text-left text-[13px] text-text-secondary transition-colors hover:text-text-primary"
        >
          <CurrentIcon
            size={11}
            strokeWidth={stroke16(1.3)}
            className="flex-shrink-0"
            style={{ color }}
          />
          <span className="truncate">{current ? categoryLabel(current) : "-"}</span>
          <SourceHint />
        </PopoverTrigger>
        <PopoverContent
          align="start"
          className="w-[300px] p-0"
          onClick={(e) => e.stopPropagation()}
        >
          <CategoryCommandPicker
            categories={categories ?? []}
            counts={counts}
            suggestedId={suggestedId}
            exclude={CELL_EXCLUDED}
            leading={
              canReset ? (
                <button
                  type="button"
                  onClick={resetToDefault}
                  className="flex w-full items-center gap-[10px] rounded-pill px-[10px] py-[9px] text-left text-[13px] text-text-secondary transition-colors hover:bg-bg-elevated hover:text-text-primary"
                >
                  <RotateCcw size={12} strokeWidth={stroke16(1.3)} className="flex-none" />
                  <span className="min-w-0 flex-1 truncate">
                    {t("transactions.resetToAutomatic")}
                  </span>
                </button>
              ) : null
            }
            onPick={(id) => {
              rememberRecent(id);
              applyCategory(id);
            }}
            onClose={() => setOpen(false)}
          />
        </PopoverContent>
      </Popover>
    </div>
  );
}
