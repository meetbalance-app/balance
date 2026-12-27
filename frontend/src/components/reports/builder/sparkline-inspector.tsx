"use client";

/**
 * Her sparkline's inspector — `BOUWERSCHERM.md` §30 and §20, drawn in `Balance - sparkline.dc.html`
 * (12 September 2026): "vier velden, de kortste van de twaalf".
 *
 * Her fields: `Titel · De reeks · Groeperen per (maand · week) · Terugblik (6 · 12 · 24) · Periode ·
 * verwijderen`.
 * "Geen waardeas (er is geen as), geen legenda, geen vergelijking, geen kleurkeuze."
 *
 * THE FRAME IS THE PANEL'S (§20): title first, period last, delete under it; what changes is the
 * middle. Two of her sentences stand in the panel as help lines, because she put them there:
 * "Geen categorie: een lijn heeft een volgorde en categorieën hebben er geen" under the grain, and
 * "De periode geeft alleen het eindpunt; de terugblik geeft de lengte" under the period.
 *
 * "DE REEKS" IS ONE SELECT OVER FIVE NAMED SERIES, each a (datasource, metric) pair the planner
 * already answers — the reader never sees a datasource key or a metric name here. The fifth, one
 * category, needs a second choice her drawing does not show but implies: which category. It appears
 * under the select only when that series is chosen.
 *
 * THE PERIOD IS A FACT, NOT A CHOOSER, like every other block's (the panel's own ruling on §20's
 * last field): the window the block read is written out, and her sentence under it.
 */

import { useT } from "@/lib/i18n/context";
import { CategoryPickerButton } from "@/components/dashboard/category-picker";
import type { CategoryRead, ReportTemplateWidget } from "@/lib/types";
import { cn } from "@/lib/utils";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import { BlockSolutionBox } from "./block-solution-box";
import { ChipRow } from "./inspector-controls";
import type { BlockEmptyReason } from "./report-block-notice";
import { localizePresetText, presetTextKey } from "./template-presets";
import { shortPeriodRange } from "./sparkline-series";

/** Her five series, in the order her select lists them. */
const SPARKLINE_SERIES = [
  { id: "balance", key: "net_worth_history", metric: "net_worth" },
  { id: "net", key: "income_vs_expense_trend", metric: "net" },
  { id: "expense", key: "income_vs_expense_trend", metric: "expense" },
  { id: "income", key: "income_vs_expense_trend", metric: "income" },
  /* Signed, like `Netto per maand`: a category is not one-directional by nature (salary is a
     category too), and the amount-sign rule gives a both-ways series its glyph. */
  { id: "category", key: "cashflow_by_category", metric: "net" },
] as const;

export type SparklineSeriesId = (typeof SPARKLINE_SERIES)[number]["id"];

const SPARKLINE_LOOKBACKS = [6, 12, 24] as const;
const SPARKLINE_GRAINS = ["month", "week"] as const;

/** Which of her five a widget is set to — `null` for a datasource the select does not name.
 *  @internal Test seam (#1560): the inspector's read, tested without drawing it. */
export function sparklineSeriesOf(widget: ReportTemplateWidget): SparklineSeriesId | null {
  const source = widget.datasource;
  if (!source) return null;
  const metric = source.metrics[0];
  const hasCategory = typeof source.filters.category_id === "string";
  const match = SPARKLINE_SERIES.find(
    (entry) =>
      entry.key === source.key &&
      entry.metric === metric &&
      (entry.id === "category") === hasCategory,
  );
  return match?.id ?? null;
}

/** The widget with its series changed and everything else — grain, lookback, title — kept.
 *  @internal Test seam (#1560): the inspector's write, tested without drawing it. */
export function withSparklineSeries(
  widget: ReportTemplateWidget,
  id: SparklineSeriesId,
  categoryId?: string,
): ReportTemplateWidget {
  const entry = SPARKLINE_SERIES.find((candidate) => candidate.id === id)!;
  const source = widget.datasource;
  const filters: Record<string, unknown> = { ...(source?.filters ?? {}) };
  if (entry.id === "category") {
    filters.category_id = categoryId ?? filters.category_id ?? "";
  } else {
    delete filters.category_id;
  }
  return {
    ...widget,
    datasource: {
      key: entry.key,
      dimensions: source?.dimensions?.length ? source.dimensions : ["month"],
      metrics: [entry.metric],
      filters,
    },
  };
}

export function SparklineInspector({
  widget,
  onChange,
  onClose,
  onDelete,
  emptyReason,
  ownWindow,
  categories,
  flat,
}: {
  widget: ReportTemplateWidget;
  onChange: (next: ReportTemplateWidget) => void;
  onClose?: () => void;
  onDelete?: () => void;
  /** Why the block drew nothing, off the resolved payload — `source_deleted` is the one this
      panel answers: the fifth series' category is gone (§26.6). */
  emptyReason?: BlockEmptyReason | null;
  ownWindow?: { fromDate: string; toDate: string } | null;
  /** For the fifth series; the picker groups a child under its parent, the panel stores the id. */
  categories?: CategoryRead[];
  flat?: boolean;
}) {
  const t = useT();
  const source = widget.datasource;
  const seriesId = sparklineSeriesOf(widget);
  const grain = source?.dimensions[0] ?? "month";
  const lookbackRaw = source?.filters.lookback;
  const lookback = typeof lookbackRaw === "number" ? lookbackRaw : 12;
  const categoryId =
    typeof source?.filters.category_id === "string" ? source.filters.category_id : "";

  const titleValue = String(widget.style?.title ?? "");
  const titleKey = titleValue ? presetTextKey(titleValue) : "";
  const titleIsPreset = Boolean(titleKey) && t(titleKey as never) !== titleKey;

  const patchFilters = (patch: Record<string, unknown>) =>
    onChange({
      ...widget,
      datasource: {
        key: source?.key ?? SPARKLINE_SERIES[0].key,
        dimensions: source?.dimensions ?? ["month"],
        metrics: source?.metrics ?? [SPARKLINE_SERIES[0].metric],
        filters: { ...(source?.filters ?? {}), ...patch },
      },
    });

  return (
    <section className={cn(flat ? "space-y-4" : "card space-y-4")} data-editing={widget.id}>
      <header className="flex items-baseline justify-between gap-2">
        <p className="min-w-0 truncate font-serif text-[14.5px] leading-tight text-text-primary">
          {localizePresetText(t, titleValue.trim()) ||
            t("reports.builderUi.widgetType.sparkline.label")}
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
          placeholder={
            titleIsPreset
              ? localizePresetText(t, titleValue)
              : t("reports.builderUi.widgetType.sparkline.label")
          }
          value={titleIsPreset ? "" : titleValue}
          onChange={(event) =>
            onChange({ ...widget, style: { ...(widget.style ?? {}), title: event.target.value } })
          }
        />
      </label>

      <div className="space-y-4">
        <label className="block space-y-1" data-panel-field="series">
          <span className="panel-field-label">{t("reports.builderUi.sparkline.series")}</span>
          <Select
            value={seriesId ?? ""}
            onValueChange={(value) =>
              onChange(withSparklineSeries(widget, value as SparklineSeriesId))
            }
          >
            <SelectTrigger
              className="h-[33px] w-full bg-bg-surface text-[12.5px]"
              aria-label={t("reports.builderUi.sparkline.series")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {SPARKLINE_SERIES.map((entry) => (
                <SelectItem key={entry.id} value={entry.id}>
                  {t(`reports.builderUi.sparkline.of.${entry.id}` as never)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </label>

        {seriesId === "category" ? (
          <label className="block space-y-1" data-panel-field="category">
            <span className="panel-field-label">{t("reports.builderUi.sparkline.category")}</span>
            {/* HER C2 (#1388): the one picker every category choice opens. The series above
              stays a select, because five named series are not categories. */}
            <CategoryPickerButton
              categories={categories ?? []}
              value={categoryId}
              onChange={(id) => patchFilters({ category_id: id })}
              placeholder={t("reports.builderUi.sparkline.pickCategory")}
              className="flex h-[33px] w-full items-center justify-between gap-2 rounded-input border border-border bg-bg-surface px-3 text-[12.5px] text-text-primary outline-none transition-colors hover:border-border-strong focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]"
            />
          </label>
        ) : null}

        <div data-panel-field="grain" className="space-y-1">
          <ChipRow
            label={t("reports.builderUi.sparkline.groupBy")}
            value={grain}
            options={SPARKLINE_GRAINS.map((value) => ({
              value,
              label: t(`reports.builderUi.sparkline.grain.${value}` as never),
            }))}
            onPick={(next) =>
              onChange({
                ...widget,
                datasource: {
                  key: source?.key ?? SPARKLINE_SERIES[0].key,
                  dimensions: [String(next)],
                  metrics: source?.metrics ?? [SPARKLINE_SERIES[0].metric],
                  filters: source?.filters ?? {},
                },
              })
            }
          />
          <p className="text-[10.5px] leading-[1.5] text-text-muted">
            {t("reports.builderUi.sparkline.noCategoryGrain")}
          </p>
        </div>

        <div data-panel-field="lookback">
          <ChipRow
            label={t("reports.builderUi.sparkline.lookback")}
            value={lookback}
            options={SPARKLINE_LOOKBACKS.map((value) => ({ value, label: String(value) }))}
            onPick={(next) => patchFilters({ lookback: Number(next) })}
          />
        </div>
      </div>

      <div className="space-y-1">
        <span className="panel-field-label">{t("reports.builderUi.fieldPeriod")}</span>
        {ownWindow ? (
          <p data-block-period-window className="text-[12.5px] leading-[16px] text-text-primary">
            {grain === "week"
              ? shortPeriodRange(ownWindow.fromDate, ownWindow.toDate)
              : shortPeriodRange(ownWindow.fromDate.slice(0, 7), ownWindow.toDate.slice(0, 7))}
          </p>
        ) : null}
        <p data-block-period="lookback" className="text-[10.5px] leading-[1.5] text-text-muted">
          {t("reports.builderUi.sparkline.periodIsTheEnd")}
        </p>
      </div>

      {/* HER §26.6: "de keuze om een andere bron te kiezen of het blok te verwijderen". The
          other source is the category field above; the box names it and carries the delete. */}
      {emptyReason === "source_deleted" && onDelete ? (
        <BlockSolutionBox
          reason="source_deleted"
          title={t("reports.builderUi.inspector.sourceDeletedTitle")}
          body={t("reports.builderUi.inspector.sourceDeletedBody")}
          action={t("reports.builderUi.deleteWidget")}
          run={onDelete}
        />
      ) : null}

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
