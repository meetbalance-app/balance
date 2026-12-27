"use client";

import { useMemo, useRef, useState } from "react";

import { useT } from "@/lib/i18n/context";
import { useDismissable } from "@/lib/use-dismissable";
import { cn } from "@/lib/utils";
import type { AccountRead, CategoryRead } from "@/lib/types";

/**
 * The report filter — her `BOUWERSCHERM.md` §23, drawn in `Balance - rapportfilter.dc.html`.
 *
 * **One choice that changes every figure on every page**, which is exactly why it is shaped the way
 * it is. Two axes and no more — accounts and categories — because her section rules the rest out by
 * name (no counterparty, no amount threshold, no search term) with the reason that settles it:
 * *"Wat elk cijfer op elke pagina verandert, moet in één zin op papier passen."* A filter a reader
 * cannot read back off the printed page is a filter that changes the report in secret.
 *
 * **Exclusion, not inclusion.** *"De lijst staat helemaal aan en je vinkt weg, zodat de neutrale
 * stand ook de volledige stand is."* So a report that has never been filtered and a report whose
 * every box is ticked are the same report, and the button reads `Filter` rather than `0 filters`.
 *
 * **Clearing lives in the panel** (§23), not as an × on the bar button: switching a filter off
 * changes every figure, and that is not something to put one mis-click away on a chrome row.
 *
 * MEASURED OFF HER DRAWING, 31 August — the panel: 296 wide, `--c-bg-surface`, radius 14, padding
 * 18. Header `Filter` at 16px beside `Wissen` at 11,5px. One 11,5px muted sentence under it. Group
 * captions at 9px/600 muted. Rows at 12,5px with a 14 × 14 box at radius 3, filled in the primary
 * ink with a white check when the row is counted and empty — with the label in the muted ink — when
 * it is not. A 10,5px footer, 12px of air above it, saying how many of how many are out.
 */

/** What the config carries, and what the planner reads back. Empty lists mean the whole report. */
export interface ReportFilterValue {
  exclude_account_ids: string[];
  exclude_category_ids: string[];
}

/** @internal Test seam (#1560): the test holds the clear button to exactly this value. */
export const EMPTY_REPORT_FILTER: ReportFilterValue = {
  exclude_account_ids: [],
  exclude_category_ids: [],
};

/** How many rows of each axis stand open before "show the rest" (her `Nog 7 categorieën · tonen`). */
const VISIBLE = 5;

export function reportFilterCount(value: ReportFilterValue | null | undefined): number {
  if (!value) return 0;
  return value.exclude_account_ids.length + value.exclude_category_ids.length;
}

function Tick({ on }: { on: boolean }) {
  return (
    <span
      aria-hidden
      className={cn(
        "flex h-[14px] w-[14px] flex-none items-center justify-center rounded-[3px] text-[9px] leading-none",
        on
          ? "bg-text-primary text-bg-surface"
          : "border border-border-strong bg-transparent text-transparent",
      )}
    >
      ✓
    </span>
  );
}

function Row({
  label,
  counted,
  onToggle,
}: {
  label: string;
  counted: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={counted}
      onClick={onToggle}
      className={cn(
        "flex w-full items-center gap-2 rounded-[6px] py-[3px] text-left text-[12.5px] transition-colors hover:bg-bg-tint",
        counted ? "text-text-primary" : "text-text-muted",
      )}
    >
      <Tick on={counted} />
      <span className="min-w-0 flex-1 truncate">{label}</span>
    </button>
  );
}

function Axis({
  caption,
  items,
  excluded,
  onToggle,
  moreLabel,
}: {
  caption: string;
  items: Array<{ id: string; name: string }>;
  excluded: string[];
  onToggle: (id: string) => void;
  moreLabel: (count: number) => string;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  /* THE EXCLUDED ROWS STAY IN VIEW even when the list is folded. A reader who ticked something off
     and then cannot see it has no way back to it except by unfolding a list they have no reason to
     think holds it — and the panel would be showing a filter without showing what it filtered. */
  const shown = useMemo(() => {
    if (open) return items;
    const head = items.slice(0, VISIBLE);
    const missing = items.filter(
      (item) => excluded.includes(item.id) && !head.some((entry) => entry.id === item.id),
    );
    return [...head, ...missing];
  }, [items, excluded, open]);
  const hidden = items.length - shown.length;

  if (items.length === 0) return null;

  return (
    <div className="space-y-[3px]">
      <p className="text-[9px] font-medium text-text-muted">{caption}</p>
      {shown.map((item) => (
        <Row
          key={item.id}
          label={item.name}
          counted={!excluded.includes(item.id)}
          onToggle={() => onToggle(item.id)}
        />
      ))}
      {hidden > 0 ? (
        <p className="text-[11.5px] text-text-muted">
          {moreLabel(hidden)}{" "}
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="text-text-primary underline decoration-border-strong underline-offset-2"
          >
            {t("reports.builderUi.filter.showAll")}
          </button>
        </p>
      ) : null}
    </div>
  );
}

export function ReportFilterFlyout({
  value,
  onChange,
  accounts,
  categories,
  open,
  onOpenChange,
  manualOutside = 0,
}: {
  value: ReportFilterValue;
  onChange: (next: ReportFilterValue) => void;
  accounts: AccountRead[];
  categories: CategoryRead[];
  /** Controlled from the studio so the inspector's *Filter openen* can open it (§23). */
  open: boolean;
  onOpenChange: (next: boolean) => void;
  /** Her A3: how many hand-kept accounts a block on this report cannot read (#642) — named
      under the sentence, "niet als waarschuwing, als mededeling"; nothing when none. */
  manualOutside?: number;
}) {
  const t = useT();
  const ref = useRef<HTMLDivElement>(null);
  useDismissable({ open, onClose: () => onOpenChange(false), inside: [ref] });

  const active = reportFilterCount(value);

  /* WHAT THE PANEL CAN OFFER. Archived categories and inactive accounts are left out: excluding
     something that no figure reads is a tick that changes nothing, and a list of them would make
     the count at the foot of the panel untrue. */
  const accountItems = useMemo(
    () => accounts.filter((a) => a.is_active).map((a) => ({ id: a.id, name: a.name })),
    [accounts],
  );
  const categoryItems = useMemo(
    () =>
      categories
        .filter((c) => !c.is_archived && !c.parent_id)
        .map((c) => ({ id: c.id, name: c.name })),
    [categories],
  );

  const total = accountItems.length + categoryItems.length;

  function toggle(axis: "exclude_account_ids" | "exclude_category_ids", id: string) {
    const current = value[axis];
    onChange({
      ...value,
      [axis]: current.includes(id) ? current.filter((entry) => entry !== id) : [...current, id],
    });
  }

  return (
    <div ref={ref} className="relative flex">
      <button
        type="button"
        data-report-filter-button
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => onOpenChange(!open)}
        /* HER TWO SHAPES. Without a filter it is the same quiet control as the period button beside
           it; with one it takes the filled chip — `--c-selected-bg` behind the primary ink at
           weight 600 — and says how many. Her wording is the count, not the word plus a dot: a
           reader has to be able to tell TWO exclusions from one without opening anything. */
        className={cn(
          /* THE LEADING IS PART OF THE HEIGHT. Her `padding:7px 12px` over a 12.5px line lands on
             31px because her line box is 17px; ours inherited a 20.8px one and rendered 34.8. Every
             control in this bar now pins it, which is what makes them one row rather than four
             heights. */
          "rounded-[9px] px-[13px] py-[7px] text-[12.5px] leading-[15px] transition-colors",
          active > 0
            ? "bg-selected-bg font-medium text-text-primary"
            : "border border-ctl-line bg-ctl-bg text-text-secondary hover:border-border-strong",
        )}
      >
        {active > 0
          ? t("reports.builderUi.filter.active", { count: active })
          : t("reports.builderUi.filter.label")}
      </button>

      {open ? (
        <div
          role="dialog"
          aria-label={t("reports.builderUi.filter.label")}
          data-report-filter-panel
          className="op-overlay absolute left-0 top-10 z-30 w-[296px] rounded-card border border-border bg-bg-overlay p-[18px] shadow-overlay"
        >
          <div className="flex items-baseline justify-between gap-2">
            {/* 17, NOT THE 16 HER SHEET DRAWS. Her own G3 ruling settles this: the sizes in her
                files that sit between rungs all go to the nearest, and her section 12 names 17 as
                "hoofdblokkop, dialoogtitel" — which is what a panel heading is. 16 is not on the
                twelve-rung ladder this directory is allowed. */}
            <p className="text-[17px] text-text-primary">{t("reports.builderUi.filter.label")}</p>
            {/* HER PLACE FOR IT (§23): "Wissen staat in het paneel, niet als kruisje op de knop in
                de balk." It is absent rather than disabled when there is nothing to clear — a
                greyed control with no explanation is on her own list of things that must not
                exist. */}
            {active > 0 ? (
              <button
                type="button"
                data-report-filter-clear
                onClick={() => onChange(EMPTY_REPORT_FILTER)}
                className="text-[11.5px] text-text-primary underline decoration-border-strong underline-offset-2"
              >
                {t("reports.builderUi.filter.clear")}
              </button>
            ) : null}
          </div>
          {/* HER A3, WORD FOR WORD: "De neutrale stand is alles wat dit rapport kan zien." —
              and under it, only when something falls outside, the hand-kept accounts a cashflow
              block cannot read: "het getal noemt zijn grond". */}
          <p
            data-report-filter-note
            className="mt-[6px] text-[11.5px] leading-[1.5] text-text-muted"
          >
            {t("reports.builderUi.filter.scopeNote")}
          </p>
          {manualOutside > 0 ? (
            <p
              data-report-filter-manual-outside
              className="mt-[4px] text-[11.5px] leading-[1.5] text-text-muted"
            >
              {t("reports.builderUi.filter.manualOutside", { count: manualOutside })}
            </p>
          ) : null}

          <div className="mt-[14px] space-y-[14px]">
            <Axis
              caption={t("reports.builderUi.filter.accounts")}
              items={accountItems}
              excluded={value.exclude_account_ids}
              onToggle={(id) => toggle("exclude_account_ids", id)}
              moreLabel={(count) => t("reports.builderUi.filter.moreAccounts", { count })}
            />
            <Axis
              caption={t("reports.builderUi.filter.categories")}
              items={categoryItems}
              excluded={value.exclude_category_ids}
              onToggle={(id) => toggle("exclude_category_ids", id)}
              moreLabel={(count) => t("reports.builderUi.filter.moreCategories", { count })}
            />
          </div>

          {/* THE COUNT AT THE FOOT, in her words: "2 van de 13 uitgesloten. Elk cijfer in dit
              rapport telt ze niet mee." The second sentence is the one that matters — it is the
              only place the panel says the filter reaches every figure rather than this screen. */}
          <p className="mt-[12px] border-t border-border-soft pt-[12px] text-[10.5px] leading-[1.5] text-text-muted">
            {active > 0
              ? t("reports.builderUi.filter.excludedCount", { count: active, total })
              : t("reports.builderUi.filter.nothingExcluded")}
          </p>
        </div>
      ) : null}
    </div>
  );
}
