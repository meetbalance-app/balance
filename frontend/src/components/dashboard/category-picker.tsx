"use client";

/**
 * The trigger that opens her C2 command picker: in the transaction detail drawer, and since #1388
 * on every form that chooses one category.
 */
import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { useCategoryName, useCategoryUsage, useCreateCategory } from "@/hooks/queries/categories";
import { SYSTEM_CATEGORY_IDS, chosenByFamily } from "@/lib/category-labels";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { CategoryCommandPicker, rememberRecent } from "./category-command-picker";
import type { CategoryRead } from "@/lib/types";

/** The trigger as a field in a row of fields: the app's SelectTrigger measures (40px, the whole
 *  track), so a picker that replaced a Radix select keeps the width its track gave the select. */
export const FIELD_TRIGGER =
  "flex h-10 w-full min-w-0 items-center justify-between gap-2 rounded-input border border-border bg-bg-elevated px-3 text-[13px] text-text-primary outline-none transition-colors hover:border-border-strong focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]";

/**
 * HER C2, mounted: a trigger that opens the command picker in a popover.
 *
 * The category cell on a row opens the same command picker. One picker for every category
 * choice is the whole point of building it as its own component: two pickers that resemble
 * each other is the thing this repository keeps having to clean up.
 */
export function CategoryPickerButton({
  categories,
  value,
  onChange,
  placeholder,
  className,
  exclude,
  creatable = true,
  pool,
  levels,
  noneLabel,
  ariaLabel,
}: {
  categories: CategoryRead[];
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  className?: string;
  /** More this surface may not choose, on top of the two system buckets. */
  exclude?: readonly string[];
  /** Off where the choice must be one that exists: the budget pickers choose among envelopes. */
  creatable?: boolean;
  /** Her one-row block (answer A1), handed to the picker; the trigger names it when it is the
   *  value. */
  pool?: { id: string; label: string };
  levels?: "top";
  /** A row above the list that chooses NOTHING — "No group" where a group is picked. */
  noneLabel?: string;
  ariaLabel?: string;
}) {
  const catName = useCategoryName();
  const [open, setOpen] = useState(false);
  const create = useCreateCategory();
  /* ONE CALL, WHEN IT OPENS. Her ruling: never a lookup per keystroke — the counts do not change
     while somebody is typing, and a request behind a control whose job is to answer instantly is
     the wrong place for one. `enabled` is the whole mechanism; the shared cache does the rest, so
     four triggers on one screen still make one request. */
  const { data: counts } = useCategoryUsage(open);
  const chosen = value ? categories.find((c) => c.id === value) : undefined;
  const parent = chosen?.parent_id ? categories.find((c) => c.id === chosen.parent_id) : undefined;
  /* The TRIGGER carries the parent too. A button reading "Overig" says nothing on a screen with
     two of them; "Wonen › Overig" is the same rule the rows follow, and for the same reason. */
  const label = chosen
    ? `${parent ? `${catName(parent.id, parent.name)} › ` : ""}${catName(chosen.id, chosen.name)}`
    : pool && value === pool.id
      ? pool.label
      : placeholder;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        aria-label={ariaLabel}
        className={cn(
          className ??
            /* 13, not `text-sm`'s 14 — 14 is not a rung. And `border-border` at full strength: a
               token weakened to 70% to make it fit is the accounts panel's `bg-bg-elevated/40`
               again, and the answer there was the same one — if it has to be diluted it is the
               wrong token. */
            "flex h-10 min-w-[200px] items-center justify-between gap-2 rounded-input border border-border bg-bg-elevated px-3 text-[13px] text-text-primary outline-none transition-colors hover:border-border-strong",
          "[&>span]:truncate",
        )}
      >
        <span className={cn(!chosen && value !== pool?.id && "text-text-muted")}>{label}</span>
        <ChevronDown className="h-4 w-4 shrink-0 text-text-muted" />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[300px] p-0">
        <CategoryCommandPicker
          categories={categories}
          counts={counts}
          /* A1: the picker shows DESTINATIONS. `cat_uncategorized` is the bucket you are trying
             to get out of and `cat_internal` is a conclusion the transfer matcher reaches, so
             neither is somewhere to put anything — and with the counts sorting the list, the
             uncategorised bucket held 1.145 transactions and led it. The rule sits here rather
             than at each call site because the call sites are what drifted: five components
             wrote this pair out by hand and the picker they all open was the one that did not. */
          exclude={exclude ? [...SYSTEM_CATEGORY_IDS, ...exclude] : SYSTEM_CATEGORY_IDS}
          pool={pool}
          levels={levels}
          leading={
            noneLabel ? (
              <button
                type="button"
                onClick={() => {
                  onChange("");
                  setOpen(false);
                }}
                className="flex w-full items-center gap-[10px] rounded-pill px-[10px] py-[9px] text-left text-[13px] text-text-secondary transition-colors hover:bg-bg-elevated hover:text-text-primary"
              >
                <span className="min-w-0 flex-1 truncate">{noneLabel}</span>
              </button>
            ) : undefined
          }
          onPick={(id) => {
            onChange(id);
            setOpen(false);
          }}
          /* The same shape the settings form sends, because there is one way to make a category
             and it should not depend on which screen you were on: the id is slugified from the
             name, the budget starts at zero, and it is a top-level category — a NEW group, since
             nothing here says which parent it would belong under. */
          onCreate={
            creatable
              ? async (name) => {
                  /* NO CLIENT-SIDE id — the server makes `cat_<uuid8>`. Derived from the name,
                    "Wonen & Overig" and "Wonen Overig" landed on the same slug and the reader
                    got a conflict for two names that are not the same. */
                  const made = await create.mutateAsync({
                    name,
                    icon: "tag",
                    monthly_budget: 0,
                    parent_id: null,
                  });
                  rememberRecent(made.id);
                  onChange(made.id);
                  setOpen(false);
                }
              : undefined
          }
          onClose={() => setOpen(false)}
        />
      </PopoverContent>
    </Popover>
  );
}

/**
 * HER MULTI-SELECT, mounted — answer A2 of 24 September 2026: "Meerdere categorieën: één vorm, de
 * kiezer met vinkjes." The trigger shows the first choice and how many more: "Boodschappen +2",
 * counted per family since her answer C7 of 25 September 2026 — a family ticked whole is one.
 *
 * NOTHING IS LEFT OUT AND NOTHING IS MADE. The destinations rule above is for filing; a filter asks
 * what to LOOK AT, and "show me what is not categorised" is a fair question there.
 */
export function CategoryMultiPickerButton({
  categories,
  value,
  onChange,
  placeholder,
  className,
  disabled,
  family,
}: {
  categories: CategoryRead[];
  value: readonly string[];
  onChange: (ids: string[]) => void;
  placeholder: string;
  className: string;
  disabled?: boolean;
  /** False: a parent's tick is the parent alone (see the picker's `multiple.family`). */
  family?: boolean;
}) {
  const t = useT();
  const catName = useCategoryName();
  const [open, setOpen] = useState(false);
  const { data: counts } = useCategoryUsage(open);
  /* PER FAMILY — her answer C7 of 25 September 2026: a family ticked whole is ONE, so "Wonen +2"
     is Wonen and two more families. Only what this list can show counts: an archived id from a URL
     or a preset is no choice here. */
  const known = chosenByFamily(value, categories);
  const first = known[0]?.head;
  const parent = first?.parent_id ? categories.find((c) => c.id === first.parent_id) : undefined;
  const firstName = first
    ? `${parent ? `${catName(parent.id, parent.name)} › ` : ""}${catName(first.id, first.name)}`
    : "";
  const label = !first
    ? placeholder
    : known.length > 1
      ? t("categorize.pickerFirstPlus", { first: firstName, count: known.length - 1 })
      : firstName;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger disabled={disabled} className={cn(className, "[&>span]:truncate")}>
        <span className={cn(!first && "text-text-muted")}>{label}</span>
        <ChevronDown className="h-4 w-4 shrink-0 text-text-muted" />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[300px] p-0">
        <CategoryCommandPicker
          categories={categories}
          counts={counts}
          multiple={{ chosen: value, onChange, family }}
          onClose={() => setOpen(false)}
        />
      </PopoverContent>
    </Popover>
  );
}
