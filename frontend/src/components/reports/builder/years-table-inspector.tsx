"use client";

/**
 * The years table's inspector (#1668; her answer to #1662, section 8: "dit is bouwwerk", no
 * drawing). The frame is the panel's, as every block's (§20): title first, delete last; the middle
 * is the table's one question, its lens, and a sentence that says what it reads.
 *
 * THE LENS IS THE PAGE'S THREE (#1663): per year, per month of the report's year, as a share of
 * income. It sits on the datasource's filters, not the style, because it changes what the planner
 * reads. The years end in the report's last year; there is no other period to choose.
 */
import { useT } from "@/lib/i18n/context";
import type { InsightsYearsLens, ReportTemplateWidget } from "@/lib/types";
import { cn } from "@/lib/utils";

import { ChipRow } from "./inspector-controls";
import { localizePresetText, presetTextKey } from "./template-presets";

const LENSES: readonly InsightsYearsLens[] = ["year", "month", "income"];

/** The block's lens; `year` for a block saved without one.
 *  @internal Test seam: the inspector's read, tested without drawing it. */
export function yearsTableLensOf(widget: ReportTemplateWidget): InsightsYearsLens {
  const lens = widget.datasource?.filters.lens;
  return lens === "month" || lens === "income" ? lens : "year";
}

export function YearsTableInspector({
  widget,
  onChange,
  onClose,
  onDelete,
  flat,
}: {
  widget: ReportTemplateWidget;
  onChange: (next: ReportTemplateWidget) => void;
  onClose?: () => void;
  onDelete?: () => void;
  flat?: boolean;
}) {
  const t = useT();
  const lens = yearsTableLensOf(widget);
  const titleValue = String(widget.style?.title ?? "");
  const titleKey = titleValue ? presetTextKey(titleValue) : "";
  const titleIsPreset = Boolean(titleKey) && t(titleKey as never) !== titleKey;
  const fallbackTitle = t("reports.builderUi.widgetType.years_table.label");

  return (
    <section className={cn(flat ? "space-y-4" : "card space-y-4")} data-editing={widget.id}>
      <header className="flex items-baseline justify-between gap-2">
        <p className="min-w-0 truncate font-serif text-[14.5px] leading-tight text-text-primary">
          {localizePresetText(t, titleValue.trim()) || fallbackTitle}
        </p>
        {onClose ? (
          <button
            type="button"
            onClick={onClose}
            className="flex-none px-1.5 py-px text-[11.5px] text-text-muted hover:text-text-secondary"
          >
            {t("common.close")}
          </button>
        ) : null}
      </header>

      <label className="block space-y-1">
        <span className="panel-field-label">{t("reports.builderUi.fieldTitle")}</span>
        <input
          className="block w-full rounded-[9px] border border-border bg-bg-surface px-2.5 py-2 text-[12.5px] leading-[15px] text-text-primary focus:outline-none focus:ring-2 focus:ring-focus-ring"
          placeholder={titleIsPreset ? localizePresetText(t, titleValue) : fallbackTitle}
          value={titleIsPreset ? "" : titleValue}
          onChange={(event) =>
            onChange({ ...widget, style: { ...(widget.style ?? {}), title: event.target.value } })
          }
        />
      </label>

      <div data-panel-field="lens" className="space-y-1">
        <ChipRow
          label={t("reports.builderUi.yearsTable.lens")}
          value={lens}
          options={LENSES.map((value) => ({
            value,
            label:
              value === "year"
                ? t("insightsPage.table.lensYear")
                : value === "month"
                  ? t("insightsPage.table.lensMonth")
                  : t("insightsPage.table.lensIncome"),
          }))}
          onPick={(next) =>
            onChange({
              ...widget,
              datasource: {
                key: "insights_years",
                dimensions: [],
                metrics: [],
                filters: { ...(widget.datasource?.filters ?? {}), lens: String(next) },
              },
            })
          }
        />
        <p className="text-[10.5px] leading-[1.5] text-text-muted">
          {t("reports.builderUi.yearsTable.readsWithFilter")}
        </p>
      </div>

      {onDelete ? (
        <button
          type="button"
          onClick={onDelete}
          className="mt-[18px] block w-full rounded-[9px] px-2 py-2 text-center text-[11.5px] leading-[15px] text-text-muted transition-colors hover:bg-bg-tint hover:text-text-primary"
        >
          {t("common.widgetDeleteAria")}
        </button>
      ) : null}
    </section>
  );
}
