"use client";

import { useState } from "react";
import { Tag, Tags, X } from "lucide-react";

import { CategoryCommandPicker, rememberRecent } from "./category-command-picker";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useBulkCategorize, useBulkTags, useCategories, useCategoryName } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { stroke16 } from "@/lib/icon-stroke";

/** The two the picker never offers as a filing: a move is not a category, and "none" is not one to choose. */
const NOT_A_FILING = ["cat_internal", "cat_uncategorized"] as const;

/** The action bar's own control shape — the filter row's pill, so the bar reads as the same row. */
const ACTION =
  "inline-flex items-center gap-[6px] whitespace-nowrap rounded-full border border-border bg-bg-surface px-[13px] py-[8px] text-[13px] text-text-secondary transition-colors hover:bg-bg-tint hover:text-text-primary";

/**
 * *Category* on the selection bar (#1070, F12): every ticked row takes the one category chosen
 * here, through the same `POST /transactions/bulk-categorize` the question screen uses.
 *
 * ONE STEP, AND IT TEACHES NOTHING (#1313, the owner's decision of 24 September 2026). The pick
 * files the ticked rows and that is all: `remember` goes as false, so no counterparty learns from
 * a handful of rows that may be the exception. Asking about a counterparty is the question
 * screen's, where one answer covers every row of it. The receipt names the count and the category.
 */
export function SelectionCategoryAction({
  ids,
  onDone,
}: {
  ids: readonly string[];
  /** Called after a successful filing: the selection has been acted on and is released. */
  onDone: () => void;
}) {
  const t = useT();
  const catName = useCategoryName();
  // An answer that is not a list is no categories (#1792); the table says so above the rows.
  const { data: answered } = useCategories();
  const categories = Array.isArray(answered) ? answered : undefined;
  const bulk = useBulkCategorize();
  const showToast = useUndoToast();
  const [open, setOpen] = useState(false);

  async function file(categoryId: string) {
    if (bulk.isPending) return;
    const name = catName(
      categoryId,
      categories?.find((c) => c.id === categoryId)?.name ?? categoryId,
    );
    // The reader files the ticked rows: a split one whole (#2825, TXN-14).
    const res = await bulk.mutateAsync({
      ids: [...ids],
      categoryId,
      remember: false,
      fileWhole: true,
    });
    showToast({
      message: t("transactions.selection.filedUnder", {
        count: res.updated,
        category: name,
      }),
      mergeKey: "selection-category",
    });
    setOpen(false);
    onDone();
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger className={ACTION} data-selection-action="category">
        <Tag size={11} strokeWidth={stroke16(1.3)} />
        {t("transactions.selection.category")}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[300px] p-0">
        <CategoryCommandPicker
          categories={categories ?? []}
          exclude={NOT_A_FILING}
          onPick={(id) => {
            rememberRecent(id);
            void file(id);
          }}
          onClose={() => setOpen(false)}
        />
      </PopoverContent>
    </Popover>
  );
}

/** Comma- or newline-separated, trimmed, no empties, no repeats — the shape the row editor keeps. */
function splitTags(raw: string): string[] {
  const out: string[] = [];
  for (const part of raw.split(/[,\n]/)) {
    const tag = part.trim();
    if (tag && !out.includes(tag)) out.push(tag);
  }
  return out;
}

/**
 * *Tags* on the selection bar (#1071, F49): tags typed here go ON every ticked row; a tag the
 * ticked rows already carry is listed and comes OFF them on its ×. One call, one receipt.
 *
 * `present` is what the caller can see — the ticked rows on the page in view. A tick on another
 * page keeps its tags either way: removing works on the tag named, wherever it stands.
 */
export function SelectionTagsAction({
  ids,
  present,
  onDone,
}: {
  ids: readonly string[];
  /** Tags carried by the ticked rows in view, each once, in first-seen order. */
  present: readonly string[];
  onDone: () => void;
}) {
  const t = useT();
  const bulk = useBulkTags();
  const showToast = useUndoToast();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [remove, setRemove] = useState<readonly string[]>([]);

  const add = splitTags(draft);
  const canApply = (add.length > 0 || remove.length > 0) && !bulk.isPending;

  async function apply() {
    if (!canApply) return;
    const res = await bulk.mutateAsync({ ids: [...ids], add, remove: [...remove] });
    showToast({
      message: t("transactions.selection.tagsChanged", { count: res.updated }),
      mergeKey: "selection-tags",
    });
    setOpen(false);
    setDraft("");
    setRemove([]);
    onDone();
  }

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) {
          setDraft("");
          setRemove([]);
        }
      }}
    >
      <PopoverTrigger className={ACTION} data-selection-action="tags">
        <Tags size={11} strokeWidth={stroke16(1.3)} />
        {t("transactions.selection.tags")}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[300px] p-[12px]">
        <form
          className="flex flex-col gap-[10px]"
          onSubmit={(event) => {
            event.preventDefault();
            void apply();
          }}
        >
          <label className="flex flex-col gap-[6px]">
            <span className="text-caption font-medium text-text-secondary">
              {t("transactions.selection.addTags")}
            </span>
            <input
              className="input-base"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder={t("transactions.selection.addTagsHint")}
              autoFocus
            />
          </label>
          {present.length > 0 && (
            <div className="flex flex-col gap-[6px]">
              <span className="text-caption font-medium text-text-secondary">
                {t("transactions.selection.removeTags")}
              </span>
              <div className="flex flex-wrap gap-[6px]">
                {present.map((tag) => {
                  const off = remove.includes(tag);
                  return (
                    <button
                      key={tag}
                      type="button"
                      data-selection-tag={tag}
                      aria-pressed={off}
                      onClick={() =>
                        setRemove((prev) =>
                          prev.includes(tag) ? prev.filter((x) => x !== tag) : [...prev, tag],
                        )
                      }
                      className={
                        off
                          ? "inline-flex items-center gap-[4px] rounded-full border border-expense/50 bg-expense-soft px-[9px] py-[3px] text-[11.5px] text-expense line-through"
                          : "inline-flex items-center gap-[4px] rounded-full border border-border bg-bg-surface px-[9px] py-[3px] text-[11.5px] text-text-secondary hover:border-expense hover:text-expense"
                      }
                    >
                      {tag}
                      <X size={9} strokeWidth={stroke16(1.3)} />
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          <button
            type="submit"
            disabled={!canApply}
            className="btn-primary justify-center text-[13px]"
            data-selection-tags-apply=""
          >
            {t("transactions.selection.applyTags", { count: ids.length })}
          </button>
        </form>
      </PopoverContent>
    </Popover>
  );
}
