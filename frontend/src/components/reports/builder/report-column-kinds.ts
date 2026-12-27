/**
 * What a dataset column IS, so a figure can be drawn as the thing it means.
 *
 * THE DEFECT THIS REPLACES. Every numeric cell in the printed report went through one bare
 * `Intl.NumberFormat` with `maximumFractionDigits: 2` and no currency. Measured on a real
 * eight-page export: the euro sign appeared on SEVEN amounts and on none of the other two hundred,
 * nine amounts printed with one decimal in a money column (`17.023,6` beside `4.196,58`), and a
 * transaction count sat in the same notation as a sum of money. The colour was decided the same
 * way — by the sign of the value — so an expense run-rate of € 3.415 printed in the income ink,
 * because the expense datasources return magnitudes and a magnitude is never negative.
 *
 * SO THE COLUMN NAME DECIDES, and the vocabulary is finite: fifteen datasources emit thirty column
 * names between them, measured against the running backend rather than assumed.
 *
 * MONEY IS THE DEFAULT and the exceptions are listed, which is the safer way round: a new money
 * column added on the server prints correctly without anyone touching this file, and a new COUNT
 * would print as "€ 12,00" — loud, and caught by `scripts/check_paired_sets.py`, which
 * holds this file's list against the backend's own.
 */

/**
 * The backend's `_INTEGER_METRICS` (backend/app/services/report_planner.py), mirrored.
 *
 * Kept equal by `scripts/check_paired_sets.py`. This is the #597 shape — one fact in two
 * files, one of them Python and the other TypeScript, with no layer they can share — and the house
 * answer to that shape is a gate that reads both literals and compares them.
 *
 * `age_days` is a count of DAYS rather than of things, and it is in this list for the reason the
 * module's own header gives: money is the default notation and the exceptions are what get listed.
 * Without it, a household spending thirty-four-day-old money reads as a euro amount in the legend
 * under its own line.
 *
 * KEEP PROSE OUT OF THE ARRAY. The gate reads the literal by scanning for quoted strings, so a
 * comment BETWEEN the members hands it whatever the comment quotes — this paragraph, written
 * inside the brackets, put a euro amount on the client side of the comparison.
 */
const BACKEND_INTEGER_METRICS = [
  "transaction_count",
  "position_count",
  "snapshot_count",
  "age_days",
  "occurrences",
] as const;

/**
 * Counts the backend emits that are not metrics, so they are not in the set above.
 *
 * `transactions` is a column of the `formula` datasource: a COUNT of transactions, a whole number
 * beside the money variables. Formatting it as money would put a currency sign on "how many".
 */
const EXTRA_COUNT_COLUMNS = ["transactions"] as const;

/**
 * A percentage already carries its own unit; the money formatter would add a second one.
 *
 * `utilization_pct` was missing here, so a budget's utilisation printed as `€ 87,40` — a
 * percentage priced in euros, on a page a reader compares down a column. The planner emits
 * exactly two `_pct` columns and `scripts/check_paired_sets.py` now sweeps for the suffix, so a
 * third one added on the server fails this file rather than printing money.
 */
const RATIO_COLUMNS = ["delta_pct", "utilization_pct"] as const;

/**
 * The backend's `_STOCK_METRICS`, mirrored, and held equal by the same gate.
 *
 * A READING, NOT A FLOW. A balance is what an account held at a moment, so a run of month-end
 * balances is carried but never summed: the tile reads the last row, and so does the caption
 * under a line (`legendSeries` — her 10 September: "met de huidige waarde eruit gelicht").
 * `age_days` is here for the same reason — twelve monthly ages added together is a number with
 * no meaning. One list, read by the drawer, the caption and the F13 rule that has to know what
 * the drawer will print.
 */
export const STOCK_METRIC_KEYS: ReadonlySet<string> = new Set([
  "assets",
  "liabilities",
  "net_worth",
  "value_eur",
  "balance",
  "age_days",
]);

const COUNTS = new Set<string>([...BACKEND_INTEGER_METRICS, ...EXTRA_COUNT_COLUMNS]);
const RATIOS = new Set<string>(RATIO_COLUMNS);

export type ColumnKind = "money" | "count" | "ratio";

/** What kind of number this column holds. Only ever asked about a column that IS a number. */
export function columnKind(column: string): ColumnKind {
  const key = column.toLowerCase();
  if (COUNTS.has(key)) return "count";
  if (RATIOS.has(key)) return "ratio";
  return "money";
}

/** Columns whose value genuinely points both ways — the only ones a colour may describe. */
const SIGNED_COLUMNS: ReadonlySet<string> = new Set(["net", "delta", "variance"]);

/**
 * The ink a figure in this column gets, or none when the column cannot claim a direction.
 *
 * "income" and "expense" are ONE-DIRECTIONAL: the datasource returns a magnitude and the direction
 * is a property of the column, not of the value. They take no sign glyph AND no ink — the column
 * head carries the direction. Her F5 (R11): *"In een lijst waar álles uitgaat, is rood ruis. Dan
 * staan de bedragen in --ink en is kleur voor de uitzondering"* — and an abs()-summed column has no
 * exception. The sign rule's own worked example says the same: *"no minus, no expense ink"*
 * (design-system.md, 17 August). Until 13 September this painted every expense cell clay, so a
 * category table where every row goes out was a column of warnings that distinguished nothing.
 *
 * "signed" is the two-directional case, where the value's own sign is the information. Everything
 * else is NEUTRAL, and that is a deliberate narrowing rather than an omission: a turnover volume, a
 * portfolio value or a budget line is one-directional too, so painting it green because it happens
 * to be positive claims a direction the figure does not have.
 */
/**
 * Whether a figure in this column can point either way — the ones that spell a rise with `+`.
 *
 * Her paper rule (ANTWOORD-papier-teken-en-kaart §1): "Een bedrag dat twee kanten op kan, draagt
 * op papier zijn teken als tekst — altijd." One set decides the ink AND the glyph, so a column
 * can never be coloured for a direction its figure does not spell out.
 */
export function isSignedColumn(column: string): boolean {
  return SIGNED_COLUMNS.has(column.toLowerCase());
}

export function polarityInk(column: string, value: number): string {
  if (!isSignedColumn(column)) return "";
  return value >= 0 ? "text-income" : "text-expense";
}

/**
 * A row the datasource wrote as its own subtotal — "Total income", "Net worth" — which a sum
 * over the rows must leave out or count the same money twice.
 *
 * The one test the planner's `_metric_totals` makes (`row.get("kind") == "total"`), mirrored,
 * so a page adding up rows the server did not stamp skips exactly what the server skips. `kind`
 * is emitted by the statements and by nothing else, so the test is exact on both sides.
 */
export function isSubtotalRow(row: Record<string, unknown>): boolean {
  return row.kind === "total";
}
