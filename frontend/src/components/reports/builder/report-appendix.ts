import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";

import type { LayoutSlot } from "./report-paper";
import { widgetQuestion } from "./resolution-scope";

/**
 * THE DATA APPENDIX, AS PAPER — every figure in the report, back to the rows it was made of.
 *
 * WHY IT IS HERE AGAIN. It used to be printed by `ReportPrintDocument`, and when the export became
 * the canvas (2 September) it left the building with that document. The owner's ruling the next
 * day: *"De gegevensbijlage komt terug, getekend door het canvas. Hij maakt elk cijfer naleesbaar
 * en dat is de ruggengraat van dit hele project — een cijfer dat je niet kunt natrekken is precies
 * wat we overal hebben opgeruimd."*
 *
 * AND IT COMES BACK REPAIRED. The old one announced `11 rows` in its own caption and printed six of
 * them (`rows.slice(0, 6)`), with no line saying it had stopped — so the appendix that existed to
 * make figures checkable was itself unreconcilable. Nothing here slices: an entry is a TABLE BLOCK,
 * drawn by the sheet's own table renderer, which prints every row it was handed and names what the
 * datasource did not hand over, in rows AND in money (`+19 more · € 30.017,82`).
 *
 * ONE UNIT REPEATED, WHICH IS WHY THERE IS NO RENDERER IN THIS FILE. An appendix sheet is a sheet,
 * an appendix entry is a block, and a long entry breaks across sheets with its column headers
 * repeated — all three because the appendix is laid out by `paginateFittedToRows`, the same
 * function the content pages go through. A second paginator would be a second set of rules about
 * where a table may break.
 *
 * WHICH BLOCKS GET AN ENTRY. The ones whose figures are drawn as a PICTURE. A table and a statement
 * already print their own rows on the sheet — the canvas grows them until they fit and says what
 * was left out — so an entry for them would be the same rows a second time, which is the one thing
 * her sheet may not do. A note reads no data at all.
 */

/* MODULE-PRIVATE, so no caller can build the id by hand and drift from the one this file
   mints. */
const APPENDIX_PREFIX = "appendix__";

/** Blocks that print their own rows on the sheet, so the appendix would only repeat them. */
const ALREADY_PRINTS_ITS_ROWS = new Set(["table", "statement", "note"]);

export interface AppendixEntry {
  /** The minted id, unique inside the appendix. */
  id: string;
  /** The block this entry is the reading of — the FIRST of them, when several share a question. */
  sourceWidgetId: string;
  /** Every block this one entry is the reading of, in the order they stand on the paper. */
  sourceWidgetIds: string[];
  /** A table widget over the same question, so the sheet's own renderer draws it. */
  widget: ReportTemplateWidget;
  resolved: ReportResolvedWidget;
}

/**
 * The entries, in the order the blocks stand on the paper.
 *
 * LAYOUT ORDER, NOT `widgets` ORDER — the same reason `leadWidgetOf` reads the layout: the widget
 * array agrees with what the reader sees only by convention.
 */
export function appendixEntriesOf(
  config: ReportTemplateConfig,
  resolvedOf: (widgetId: string) => ReportResolvedWidget | undefined,
  titleOf: (widget: ReportTemplateWidget) => string,
): AppendixEntry[] {
  const byId = new Map(config.widgets.map((widget) => [widget.id, widget]));
  const out: AppendixEntry[] = [];
  /* ONE ENTRY PER QUESTION, NOT PER BLOCK — and this is the rule, not a saving.
     Measured on 3 September, on `Winst & verlies` with a block added: three of its blocks read
     `income_vs_expense_trend` over the same months and metrics, so the appendix printed the SAME
     TABLE THREE TIMES, on two sheets, under a report that fitted on one. Two ways of saying the
     same thing is one too many; three copies of one table is the same fault three times. Blocks
     that ask one question have one set of rows behind them, and the entry names all of them. */
  const byQuestion = new Map<string, AppendixEntry>();
  for (const slot of config.layout) {
    const widget = byId.get(slot.widgetId);
    if (!widget) continue;
    if (ALREADY_PRINTS_ITS_ROWS.has(widget.type)) continue;
    const resolved = resolvedOf(widget.id);
    /* NOTHING TO READ BACK. A block that drew nothing has no figures behind it, and its own sheet
       already carries the sentence saying which of the three reasons it was. An appendix of empty
       tables would be the report claiming to be checkable where there is nothing to check. */
    if (!resolved || (resolved.dataset?.length ?? 0) === 0) continue;
    const question = widgetQuestion(widget);
    const standing = byQuestion.get(question) ?? coveringEntry(byQuestion, widget, resolved);
    if (standing) {
      standing.sourceWidgetIds.push(widget.id);
      standing.widget = {
        ...standing.widget,
        style: {
          ...standing.widget.style,
          title: `${String(standing.widget.style?.title ?? "")} · ${titleOf(widget)}`,
        },
      };
      continue;
    }
    const id = `${APPENDIX_PREFIX}${widget.id}`;
    const entry: AppendixEntry = {
      id,
      sourceWidgetId: widget.id,
      sourceWidgetIds: [widget.id],
      widget: {
        ...widget,
        id,
        type: "table",
        /* THE BLOCK'S OWN TITLE, so the reader can put the entry beside the picture it explains.
           `totalRow` is dropped: the entry is the rows, and a total it computes from the rows it
           was handed would contradict the omitted-value line right under it whenever the resolver
           capped the dataset. */
        style: { ...widget.style, title: titleOf(widget), totalRow: false },
      },
      resolved: { ...resolved, widget_id: id },
    };
    byQuestion.set(question, entry);
    out.push(entry);
  }
  return out;
}

/**
 * AN ENTRY WHOSE TABLE ALREADY HOLDS THIS BLOCK'S FIGURES — same source, same grouping, same
 * filters, and every column this block asks for already among its own.
 *
 * MEASURED ON `Winst & verlies`, 3 September: its bar reads `income_vs_expense_trend` for
 * `[income, expense, net]` and its two key figures read the same source and grouping for `[net]`
 * and `[income]`. Keyed on the question alone those are three different questions, so the appendix
 * printed three tables of ONE ROW each — 270px of head, column row and rule for three numbers that
 * were already printed, side by side, in the table above them.
 *
 * IT FOLDS ONLY WHEN THE ROWS ARE LITERALLY THERE: the columns are read off the standing entry's
 * own DATASET, not off what it asked for, so a block is never sent to a table that does not carry
 * its figure. Anything else keeps its own entry.
 */
function coveringEntry(
  byQuestion: Map<string, AppendixEntry>,
  widget: ReportTemplateWidget,
  resolved: ReportResolvedWidget,
): AppendixEntry | undefined {
  const source = widget.datasource;
  if (!source) return undefined;
  const same = (a: readonly unknown[] | undefined, b: readonly unknown[] | undefined) =>
    JSON.stringify(a ?? []) === JSON.stringify(b ?? []);
  const wanted = [...(source.dimensions ?? []), ...(source.metrics ?? [])];
  if (wanted.length === 0) return undefined;
  for (const entry of byQuestion.values()) {
    const theirs = entry.widget.datasource;
    if (!theirs || theirs.key !== source.key) continue;
    if (!same(theirs.dimensions, source.dimensions)) continue;
    if (JSON.stringify(theirs.filters ?? {}) !== JSON.stringify(source.filters ?? {})) continue;
    /* THE COLUMNS THE STANDING TABLE ACTUALLY DREW, and its rows must be this block's rows too:
       a table of one month cannot stand in for a series of twelve. */
    const columns = new Set(Object.keys(entry.resolved.dataset?.[0] ?? {}));
    if ((entry.resolved.dataset?.length ?? 0) !== (resolved.dataset?.length ?? 0)) continue;
    if (wanted.every((column) => columns.has(column))) return entry;
  }
  return undefined;
}

/** One full-width slot per entry, stacked. The fitted pass gives each the height its rows need. */
export function appendixLayoutOf(entries: AppendixEntry[]): LayoutSlot[] {
  return entries.map((entry, index) => ({ widgetId: entry.id, x: 0, y: index, w: 12, h: 3 }));
}

/**
 * WHAT THE FIRST APPENDIX SHEET SPENDS ON SAYING WHAT IT IS, over the running head.
 *
 * A caption and its rule, in the shape of a block head: an 11.5px line on 1.5 with 16px under it
 * and a hairline, plus the 10.5px sentence above it. Reserved here and drawn on the sheet from the
 * same constant, which is the rule the three bands of `report-paper.ts` were given.
 */
export const APPENDIX_CAPTION_HEIGHT = 52;

/**
 * THE POPULATION AN APPENDIX SENTENCE MAY CLAIM (rule 45, #788): the rows the document was handed
 * and the rows the datasource held, so the send route can say `3 of 2,617 rows` instead of
 * calling the delivered three the whole. `total_rows` is stamped by the server before
 * `_apply_row_limit` cuts; absent on an archived payload that predates the field, and there the
 * honest whole is the delivered count — a page cannot measure what it was never sent. A total
 * SMALLER than the delivered count is not trusted either, for the same reason the KPI head
 * refuses it (`wholeDatasetRows`).
 *
 * A BLOCK HANDED NOTHING CLAIMS NOTHING. A refused block contributes nothing downstream, and the
 * total on its stale answer is the population of a question nobody is asking any more.
 */
export function appendixPopulation(
  resolved: Pick<ReportResolvedWidget, "total_rows"> | undefined,
  rows: readonly unknown[],
): { shown: number; total: number } {
  const shown = rows.length;
  if (shown === 0) return { shown: 0, total: 0 };
  const total = resolved?.total_rows;
  return { shown, total: typeof total === "number" && total > shown ? total : shown };
}
