/**
 * THE WORKBOOK'S OWN WORDS, IN THE READER'S LANGUAGE — the owner's ruling of 3 September:
 * "De XLS is Nederlands als het rapport Nederlands is."
 *
 * WHY THEY TRAVEL RATHER THAN BEING LOOKED UP ON THE SERVER: every translation in this app lives in
 * `lib/i18n/messages`, on this side. The workbook was English throughout on a Dutch report — the
 * tab index, the three column heads, every dataset column head, the empty-block sentence, and the
 * block type, which read `Sankey` in a column called `Type`. A second copy of twenty-two locales on
 * the backend would be a second thing to keep in step; the client already has the words and sends
 * them.
 *
 * ONE LIST FOR TWO CALLERS (#1790). The export sends these with its request. A schedule has no
 * reader at a keyboard, so the dispatcher asks `/render/workbook-labels` for the same words in the
 * schedule's language — until then an xlsx schedule's workbook stayed English. Both read them here.
 *
 * NO CLIENT MODULE UNDER THIS ONE. The route runs it on the server, where a function exported by a
 * `"use client"` module is a reference and not a function. So the column head is a local copy of
 * `formatDisplayLabel`, whose file is a client module (and a money-guarded one) — the way
 * `report-block-notice.tsx` keeps its own `tr` — and `workbook-labels.test.ts` holds the two to one
 * answer for every key either knows.
 */
import type { ReportResolvedWidget } from "@/lib/types";
import { workbookNameWords } from "./dimension-cell-label";
import { blockEmptySentence } from "./report-block-notice";
import { labelFor } from "./widget-labels";

type TFn = (key: string, vars?: Record<string, string | number>) => string;

/** A block as far as its words go: which it is, what kind, its rows, and how many there were. */
export type WorkbookBlock = Pick<
  ReportResolvedWidget,
  "widget_id" | "widget_type" | "dataset" | "total_rows"
>;

/* The print document's own list, for a key the dictionary does not hold. */
const DISPLAY_LABELS: Record<string, string> = {
  utilization_pct: "Utilization",
  net_worth: "Net worth",
  assets: "Assets",
  liabilities: "Liabilities",
  transaction_count: "Transactions",
  snapshot_count: "Snapshots",
  amount: "Amount",
  volume: "Volume",
  income: "Income",
  expense: "Expenses",
  net: "Net",
  budget: "Budget",
  actual: "Actual",
  variance: "Variance",
  merchant: "Merchant",
  category: "Category",
  investment_kind: "Investment type",
  position_count: "Positions",
};

/** The heading the PAPER prints over a column: `formatDisplayLabel`'s answer, from a copy of it.
 *  @internal Test seam (#1790): the test holds the copy to the original, key by key. */
export function columnHead(value: string | undefined, t: TFn): string {
  const raw = String(value ?? "").trim();
  if (!raw) return "-";
  const key = `reports.builderUi.fieldLabel.${raw}`;
  const translated = t(key);
  if (translated !== key) return translated;
  const mapped = DISPLAY_LABELS[raw];
  if (mapped) return mapped;
  return raw
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

/**
 * Every word the workbook prints that does not depend on the screen it was asked from: the tab
 * index and its three heads, the notes' heads, the empty-block sentences, each column head (the
 * paper's own, so the workbook's heading and the printed one cannot drift), each block type, the
 * rest line of a block that was cut, and the names in the cells. The period, the source and the
 * moment of updating are the caller's.
 */
export function workbookLabels(widgets: readonly WorkbookBlock[], t: TFn): Record<string, string> {
  return {
    overview: t("reports.builderUi.xlsx.overview"),
    sheet: t("reports.builderUi.xlsx.sheet"),
    type: t("reports.builderUi.xlsx.type"),
    rows: t("reports.builderUi.xlsx.rows"),
    notes: t("reports.builderUi.xlsx.notes"),
    page: t("reports.builderUi.xlsx.page"),
    note: t("reports.builderUi.widgetType.note.label"),
    empty_no_rows: blockEmptySentence("no_rows", t),
    empty_source_unavailable: blockEmptySentence("source_unavailable", t),
    empty_filtered_out: blockEmptySentence("filtered_out", t),
    empty_source_deleted: blockEmptySentence("source_deleted", t),
    /* The rates the figures stand on (#2008), named on the Report tab as the PDF names them. */
    fx_estimate: t("currency.fallbackRate"),
    fx_stale: t("currency.staleRate"),
    ...Object.fromEntries(
      [
        ...new Set(
          widgets.flatMap((widget) => (widget.dataset ?? []).flatMap((row) => Object.keys(row))),
        ),
      ].map((column) => [`column.${column}`, columnHead(column, t)]),
    ),
    ...Object.fromEntries(
      [...new Set(widgets.map((widget) => widget.widget_type))].map((type) => [
        `type.${type}`,
        labelFor(type, t),
      ]),
    ),
    /* THE REST, IN THE READER'S WORDS (#1269 rule 46): the sheet's "de overige 19" for a block
       whose datasource held more rows than the slice, sent per widget so the workbook's line reads
       as the paper's does. Only for the blocks that were cut. */
    ...Object.fromEntries(
      widgets.flatMap((widget) => {
        const omitted = (widget.total_rows ?? 0) - (widget.dataset ?? []).length;
        return omitted > 0
          ? [[`rest.${widget.widget_id}`, t("reports.builderUi.xlsx.rest", { count: omitted })]]
          : [];
      }),
    ),
    /* THE NAMES IN THE CELLS (#1782): the planner's own (a flow's `Income`, `Drawdown`, a
       statement's `Total income`) and the curated categories, which the server writes as they are
       stored — in English. Only where the sheet's spelling differs, so the words stay few;
       `workbookNameWords` holds the two keys the workbook reads. */
    ...Object.fromEntries(widgets.flatMap((widget) => workbookNameWords(widget.dataset ?? [], t))),
  };
}
