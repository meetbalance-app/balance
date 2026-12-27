/**
 * Widget-type labels — the neutral home for `labelFor`.
 *
 * This lived in `layout-grid-canvas.tsx`, which meant `report-print-document.tsx` — the
 * file that renders the real report and the PDF — imported from the canvas, a placeholder
 * surface that draws a hardcoded `MINI_SERIES`. The durable file depended on the
 * disposable one, so deleting or gutting the canvas would have broken the PDF.
 *
 * Nothing here knows about layout, drag handles or previews. Both the canvas and the
 * print document import from this module instead of from each other.
 */
import type { ReportWidgetType } from "@/lib/types";

/** English chart-type names, used when no translator is available. Not exported:
 *  `labelFor` is the only intended way in, so a caller cannot read a raw English label
 *  by accident and skip localisation. */
const CHART_TYPE_LABELS: Record<string, string> = {
  /* THE WORD IS BANNED, THE BLOCK IS NOT. `sankey` is the stored key of the block that draws her
     money-flow bar, and renaming a key that sits in four shipped presets and in every saved report
     buys a config migration for nothing. What a reader can SEE is the label, and this is the last
     place in the app that still read "Sankey": all twenty-two locales have said Flow/Stroom since
     the palette was rewritten, and this English fallback simply never followed. */
  sankey: "Flow",
  bar: "Bar",
  stacked_bar: "Stacked bar",
  line: "Line",
  scatter: "Scatter",
  radar: "Radar",
  pie: "Donut",
  area: "Area",
  kpi: "KPI",
  custom_kpi: "Custom KPI",
  table: "Table",
  statement: "Statement",
  note: "Note",
  sparkline: "Sparkline",
  years_table: "Where your money goes",
} satisfies Record<ReportWidgetType, string>;

/**
 * Chart-type tag. Localised via the shared widget-type labels when a translator is
 * passed (so the tag matches the palette in the active locale); else the English
 * chart-type name.
 */
export function labelFor(
  widgetType: string,
  t?: (key: string, vars?: Record<string, string | number>) => string,
): string {
  const fallback = CHART_TYPE_LABELS[widgetType] ?? widgetType;
  if (t) {
    const key = `reports.builderUi.widgetType.${widgetType}.label`;
    const v = t(key);
    if (v !== key) return v;
  }
  return fallback;
}

/**
 * A datasource's own name, in the reader's language — the `datasource.<key>.label` the inspector
 * shows one line under a block's title. The appendix's `{type} · {datasource} · {rows}` line
 * humanised the raw key instead, so a Dutch sheet read `Top Categories By Spend` under a block
 * the inspector had called `Top categorieën op uitgaven`. A key the dictionary has no label for
 * is humanised the way a column head is, never printed raw.
 */
export function datasourceLabel(
  key: string | undefined,
  t: (key: string, vars?: Record<string, string | number>) => string,
): string {
  const raw = String(key ?? "").trim();
  if (!raw) return "-";
  const named = t(`reports.builderUi.datasource.${raw}.label`);
  if (named !== `reports.builderUi.datasource.${raw}.label`) return named;
  return raw
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}
