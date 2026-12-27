/**
 * The two lines her §26 puts UNDER a block, and the arithmetic that decides whether to.
 *
 * Both are sentences a report says about its own figures, and both are wrong more often than they
 * are right if the condition is guessed. So the conditions live here, as pure functions with their
 * own tests, rather than inside the drawer where the only way to check them is to look at a page.
 *
 *   §26.2 — "Een totaal is de som van de onafgeronde waarden, in één keer afgerond. Nooit de som
 *            van de afgeronde onderdelen. Liggen de zichtbare delen daardoor een cent naast het
 *            totaal, dan wordt dat gezegd, in één regel onder het blok — en alleen als het
 *            verschil er echt is."
 *
 *   §26.1 — "In Overzicht staat een overboeking tussen eigen rekeningen er helemaal niet, met een
 *            voetnoot op het vel die dat zegt."
 *
 *   F13   — "Staat er op een oppervlak (een vel, een kaart, een tabel) ten minste één kastlijntje,
 *            dan staat onderaan dat oppervlak één regel: — betekent: niet gemeten. Nul is een
 *            meting en staat als € 0,00. Eén keer per oppervlak, nooit per cel, en hij verdwijnt
 *            zodra er geen kastlijntje meer staat."
 */

import { getBaseCurrency } from "@/lib/installation-region";
import { minorExponent } from "@/lib/money";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";
import { printedMinor } from "@/lib/utils";

import { isSubtotalRow, STOCK_METRIC_KEYS } from "./report-column-kinds";
import { type ResolvedPeriod, widgetAnswerState } from "./resolution-scope";
import { legendSeries } from "./series-legend";

function numberOf(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

export type RoundingGap = { shown: number; total: number; difference: number };

/**
 * The rounding difference her §26.2 wants said out loud — or `null`, which is the usual answer.
 *
 * THREE THINGS HAVE TO BE TRUE, and the second is the one that matters.
 *
 * 1. The block carries a stamped total. Without it there is nothing to compare the rows against,
 *    and adding them up to make one would be measuring the page against itself.
 *
 * 2. THE BLOCK DRAWS EVERY ROW. A table cut to twenty-five of two hundred also fails to add up to
 *    its total, by a great deal, and for a completely different reason. Calling that "afronding"
 *    would put a reassuring sentence under the one difference a reader most needs to distrust —
 *    it is the exact failure mode her whole section exists to prevent.
 *
 * 3. The gap is the size a rounding gap can be: at least half a cent, and at most half a cent per
 *    row. A larger gap is not rounding, whatever else it is, and this returns null rather than
 *    naming it wrongly.
 *
 * "A CENT" IS THE CURRENCY'S OWN MINOR UNIT (#1906): a yen report prints whole yen and a dinar
 * report prints fils, so the parts are added on the grid `currency` prints them on — the report's
 * figures are in the installation's base, which is the default.
 */
export function roundingGap(
  resolved: ReportResolvedWidget | undefined | null,
  rows: ReadonlyArray<Record<string, unknown>>,
  metricKey: string | undefined,
  currency: string = getBaseCurrency(),
): RoundingGap | null {
  if (!resolved || !metricKey) return null;

  const total = numberOf(resolved.question?.totals?.[metricKey]);
  if (total === null) return null;

  // (2) — the stamp counts the whole set; the page may hold a slice of it.
  const stampedRows = resolved.total_rows;
  if (typeof stampedRows === "number" && stampedRows !== rows.length) return null;

  /* THE PARTS AS THEY ARE PRINTED, which is what her §26.2 is about: "wijken de ZICHTBARE delen
     >= 0,01 af". This added the RAW values, and on real data that can never differ from the total —
     the planner's total IS the sum of the values it sent. Measured on a ledger planted for her own
     case (three categories of 333,333... under a stamped total of 1.000,00): the sheet printed
     333,33 three times over a total of 1.000,00 and this function returned null.

     IT WENT UNSEEN BECAUSE THE TEST'S OWN ROWS WERE ALREADY ROUNDED — `[{amount: 333.33}, ...]`,
     which no planner sends. A fixture in a shape the app never produces is a gate that is green
     about nothing. The test now carries both shapes.

     Each part is the minor units the formatter prints for it (`printedMinor`: rounded as `Intl`
     rounds, never `toFixed`, which put 1.045 at 1.04 under a row the page prints as €1.05), and
     the parts are added as whole minor units, so the sum carries no float of its own. */
  const exponent = minorExponent(currency);
  const unit = 10 ** -exponent;
  let shownMinor = 0;
  for (const row of rows) {
    const value = numberOf(row[metricKey]);
    // A row the planner could not measure is not a zero. One of those and the sum is not a sum.
    if (value === null) return null;
    const printed = printedMinor(value, currency);
    // A figure past what a number holds exactly is not a part this line can add.
    if (printed === null) return null;
    shownMinor += printed.minor;
  }
  const shown = shownMinor / 10 ** exponent;

  const difference = total - shown;
  const magnitude = Math.abs(difference);
  if (magnitude < unit / 2) return null;
  // (3) — the ceiling grows with the rows, because every rounded row can be off by half a unit.
  if (magnitude > Math.max(unit, (rows.length * unit) / 2)) return null;

  return { shown, total, difference };
}

/**
 * Whether this block owes her §26.1 footnote.
 *
 * A statement leaves transfers between the household's own accounts out of every line, which is
 * right and which is invisible: the reader sees a total that does not match the money that left
 * the account, and nothing on the page says why. The flow carries the same fact the other way —
 * it DRAWS the branch — so it owes the footnote for the opposite reason: the branch is there and
 * a reader has to be told it is not spending.
 */
export function owesTransferFootnote(
  widget: ReportTemplateWidget,
  options: { flowShowsOwnAccounts?: boolean } = {},
): boolean {
  const excludesInternal = widget.datasource?.filters?.exclude_internal !== false;
  if (!excludesInternal) return false;
  if (widget.type === "statement") return true;
  return widget.type === "sankey" && options.flowShowsOwnAccounts === true;
}

export type FlowCut = { shown: number; total: number };

/**
 * Whether the printed flow's `Total in` is a sum over a SLICE, and how big the slice is.
 *
 * `_apply_row_limit` cuts a widget's dataset server-side, so the rows a flow is handed can be
 * fewer than the rows the datasource held — and the ledger's total is then the sum of a slice
 * under a line that reads as the whole (#737, table 1). The table reads `question.totals` for
 * exactly this case. THE FLOW CANNOT, which is why the answer here is a sentence and not a
 * figure: on `money_flow` every row is one leg of a flow through the hub, so the stamp adds the
 * income side AND the spending side — the paper test's household earns 7.800 and would stamp
 * 15.600 — and on a one-flow-per-row datasource the `amount` column is signed
 * (`sum(Transaction.amount)`), so the stamp is a net while the ledger sums magnitudes. A figure
 * that is wrong on both shipped shapes does not go on the page.
 *
 * Null when nothing was cut, and on an archived payload that predates `total_rows` — there the
 * honest answer is to claim nothing, as the table's own "the other N" line has it.
 */
export function flowCut(
  resolved: ReportResolvedWidget | undefined | null,
  rows: ReadonlyArray<Record<string, unknown>>,
): FlowCut | null {
  const total = resolved?.total_rows;
  if (typeof total !== "number" || total <= rows.length) return null;
  return { shown: rows.length, total };
}

/**
 * Whether this block prints her not-measured mark anywhere — the condition for her F13 line.
 *
 * THE SURFACE IS THE BLOCK. Her rule names "een vel, een kaart, een tabel"; on the canvas the sheet
 * is a thing, on the mailed document it is not ("kent een route geen vellen, dan is het blok het
 * vel", her A8), and a line that stands under the same block on both keeps the canvas a preview of
 * the page. The height it takes is reserved on the sheet the way §26.2's line is — from this same
 * answer, so the reservation and the drawing cannot disagree.
 *
 * IT READS WHAT THE PAGE READS, branch by branch, because "prints a dash" is decided in the drawer
 * and nowhere else: a tile prints its one whole figure, a statement prints every `amount`, a table
 * prints every asked-for cell and — with a total row — every stamp, and a chart prints the caption
 * figure `legendSeries` hands it. A pie names a row it could not measure under its ring with the
 * mark, a flow's ledger is sums of drawn bands, a note and a sparkline print no figure that can
 * be withheld. `dash-legend.test.tsx` holds each branch against the
 * rendered block, so this cannot drift from the page without a test saying so.
 */
export function blockPrintsNotMeasured(
  widget: ReportTemplateWidget,
  resolved: ReportResolvedWidget | undefined | null,
  period: ResolvedPeriod | null,
): boolean {
  const rows = (resolved?.dataset ?? []) as ReadonlyArray<Record<string, unknown>>;
  // No rows is the empty state: a sentence, never a dash — and so is a stale answer, whose rows
  // the drawer refuses to draw at all.
  if (!resolved || rows.length === 0) return false;
  if (widgetAnswerState(widget, resolved, period) === "stale") return false;
  const asked = widget.datasource?.metrics ?? [];
  switch (widget.type) {
    case "note":
    case "sparkline":
    case "sankey":
      return false;
    case "pie": {
      /* A CATEGORY THE PLANNER COULD NOT MEASURE IS NAMED UNDER THE RING with her mark: the ring
         draws no wedge for it, and the legend is where a donut's figures stand (her §25). A legend
         with no figures at all prints no mark. */
      if (String(widget.style?.legendValue ?? "amount") === "none") return false;
      const metric = metricKeysOf(asked, rows)[0];
      return metric ? rows.some((row) => numberOf(row[metric]) === null) : false;
    }
    case "statement":
      return rows.some((row) => numberOf(row.amount) === null);
    case "kpi":
      return asked[0] ? wholeFigure(resolved, rows, asked[0]) === null : false;
    case "custom_kpi": {
      const metric = asked[0];
      if (!metric) return true;
      const aggregation = String(widget.style?.aggregation ?? "sum");
      // A count can always be counted; `latest` reads the last row as the tile does.
      if (aggregation === "count") return false;
      if (aggregation === "latest") return numberOf(rows[rows.length - 1]?.[metric]) === null;
      return wholeFigure(resolved, rows, metric) === null;
    }
    case "table": {
      const metrics = metricKeysOf(asked, rows);
      if (rows.some((row) => metrics.some((key) => numberOf(row[key]) === null))) return true;
      if (!widget.style?.totalRow) return false;
      // The total row prints the stamp of every numeric column, and a column it does not carry
      // prints the mark — the same rule the drawer writes above its `<tfoot>`.
      const totals = resolved.question?.totals;
      return columnsOf(widget, rows, metrics).some(
        (column) =>
          (metrics.includes(column) || rows.some((row) => numberOf(row[column]) !== null)) &&
          numberOf(totals?.[column]) === null,
      );
    }
    default:
      return legendSeries(resolved, rows, metricKeysOf(asked, rows), (key) => key).some(
        (series) => series.value === null,
      );
  }
}

/**
 * Whether the mailed document's data appendix prints her not-measured mark anywhere — the
 * condition for one F13 line under the appendix. The appendix is ONE surface: "één keer per
 * oppervlak, nooit per cel", so three of its tables with a hole each earn one line, not three.
 *
 * IT READS WHAT THE APPENDIX PRINTS: the columns the summary chose, the first six rows (the
 * appendix's own cap, `rows.slice(0, 6)`), and only the asked-for metric columns — a hole in one
 * of those is the one cell the appendix prints as the mark. A label that is missing prints a
 * hyphen there, not the mark, and a row past the sixth is not on the page at all.
 */
export function appendixPrintsNotMeasured(
  summaries: ReadonlyArray<{
    widget: ReportTemplateWidget;
    rows: ReadonlyArray<Record<string, unknown>>;
    columns: ReadonlyArray<string>;
  }>,
): boolean {
  return summaries.some((summary) => {
    const asked = summary.widget.datasource?.metrics ?? [];
    const metricColumns = summary.columns.filter((column) => asked.includes(column));
    if (metricColumns.length === 0) return false;
    return summary.rows
      .slice(0, 6)
      .some((row) => metricColumns.some((column) => row[column] == null));
  });
}

/** The stamped whole, else the sum over the rows — with a hole being a hole, as the tile has it. */
function wholeFigure(
  resolved: ReportResolvedWidget,
  rows: ReadonlyArray<Record<string, unknown>>,
  metric: string,
): number | null {
  const stamped = numberOf(resolved.question?.totals?.[metric]);
  if (stamped !== null) return stamped;
  if (STOCK_METRIC_KEYS.has(metric)) return numberOf(rows[rows.length - 1]?.[metric]);
  let sum = 0;
  for (const row of rows) {
    if (isSubtotalRow(row)) continue;
    const value = numberOf(row[metric]);
    if (value === null) return null;
    sum += value;
  }
  return sum;
}

/** The metric columns the drawer detects: the asked-for ones that answered, else row zero's figures. */
function metricKeysOf(
  asked: ReadonlyArray<string>,
  rows: ReadonlyArray<Record<string, unknown>>,
): string[] {
  const present = asked.filter((key) => rows.some((row) => numberOf(row[key]) !== null));
  if (present.length > 0) return present;
  if (asked.length > 0) return [];
  const first = rows[0];
  if (!first) return [];
  return Object.keys(first).filter((key) => rows.some((row) => numberOf(row[key]) !== null));
}

/** Every column a table draws: its dimensions before its metrics, as the drawer orders them. */
function columnsOf(
  widget: ReportTemplateWidget,
  rows: ReadonlyArray<Record<string, unknown>>,
  metrics: ReadonlyArray<string>,
): string[] {
  const preferred = (widget.datasource?.dimensions ?? []).filter((key) =>
    rows.some((row) => row[key] !== undefined && row[key] !== null),
  );
  const first = rows[0] ?? {};
  const dimensions =
    preferred.length > 0 ? preferred : Object.keys(first).filter((key) => !metrics.includes(key));
  return [...dimensions, ...metrics];
}
