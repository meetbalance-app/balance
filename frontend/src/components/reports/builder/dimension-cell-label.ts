import { periodKeyLabel } from "./block-span";

type TFn = (key: string, vars?: Record<string, string | number>) => string;

/* THE PLANNER'S OWN NAMES (#1683). A flow's nodes (`source`, `target`) and a statement's lines
   (`label`) come from the planner in English — `Income`, `Drawdown`, `Uncategorized`, `Total
   income` — and that name is the key the dictionary holds them under,
   `reports.builderUi.serverLabel.<slug>`: the rule the flow and the statement on the sheet already
   print by (`localizeServerLabel` in the print document). The shelf tile and the data appendix
   printed the stored English on a Dutch sheet. A name without a key is the reader's own category
   or account, and stands as it came. */
const PLANNER_NAMED = new Set(["source", "target", "label"]);

/* THE ID OF THE CATEGORY A NAME CELL HOLDS, when its row carries one (#912, #1782): beside the
   `category` column as `category_id`, and beside any other name as `<column>_category_id` — a
   flow's end (`source_category_id`, `target_category_id`, a flow row has two names and one of them
   is the planner's hub) or a statement's line (`label_category_id`). */
function categoryIdOf(row: Record<string, unknown>, column: string): string | null {
  if (column !== "category" && !PLANNER_NAMED.has(column)) return null;
  const id = row[column === "category" ? "category_id" : `${column}_category_id`];
  return typeof id === "string" && id ? id : null;
}

/* The spelling of a cell that holds a NAME, or null when the column holds none. A cell whose row
   carries its category's id is a category and is named as one — never by the planner's names,
   which a reader's own category may happen to share ("Savings"). */
function nameLabel(row: Record<string, unknown>, column: string, t: TFn): string | null {
  const stored = String(row[column] ?? "-");
  const id = categoryIdOf(row, column);
  if (column === "category" || id) {
    if (id) {
      const key = `categoryNames.${id}`;
      const named = t(key);
      if (named !== key) return named;
    }
    return stored;
  }
  if (PLANNER_NAMED.has(column)) {
    const slug = stored
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_|_$/g, "");
    const key = `reports.builderUi.serverLabel.${slug}`;
    const named = slug ? t(key) : key;
    return named !== key ? named : stored;
  }
  return null;
}

/**
 * WHAT A CELL IS, for a surface that joins rows on it — a flow's node (#1782). A category is its
 * id at its column; anything else is its name, trimmed. The planner used to tell a category from
 * the hub of the same name by padding the hub's name with spaces, and the flow trims a name, so a
 * category called "Income" became the hub again on the sheet and its flow was dropped as a loop
 * onto itself.
 *
 * THE COLUMN IS PART OF IT (#1686). The household flow puts a category that both received and
 * spent on both sides of the hub, with each amount. Keyed on its id alone, its two ends were one
 * node: a pivot, which the flow leaves out of both columns as it does the hub, and on the screen a
 * loop through the hub that a Sankey cannot draw. A category is never a flow's pivot — the hub is
 * the planner's own name — so its end decides which node it is.
 */
export function cellKey(row: Record<string, unknown>, column: string): string {
  const id = categoryIdOf(row, column);
  return id ? `#${column}:${id}` : String(row[column] ?? "").trim();
}

/**
 * THE SPELLING OF A DIMENSION CELL, in one place for the table block, the data appendix and the
 * shelf tile.
 *
 * A period key is spelled (`2026-08` → `aug 2026`). A category is NAMED BY ITS ID (#912):
 * `categoryNames.<id>` is the only place that knows what a curated category is called in the
 * reader's language, while the `category` column carries the STORED name — English on every
 * install, and "Uncategorized" where the dictionary says "Uncategorised". The id rides on the row
 * only when the block asked for it (`category_id` among its dimensions); without it the stored
 * name stands, because a name is never guessed. The pie has drawn its slices by this rule since
 * #912; the table's category cell printed the stored name beside a pie that had translated it.
 * A name the planner made up itself is looked up by that name (above).
 * Anything else stands as it came, and a missing label keeps its hyphen.
 */
export function dimensionCellLabel(row: Record<string, unknown>, column: string, t: TFn): string {
  return nameLabel(row, column, t) ?? periodKeyLabel(String(row[column] ?? "-"), t);
}

/**
 * THE NAMES A BLOCK'S ROWS GIVE ONE COLUMN, key → spelled (#1782), for a surface that is handed a
 * cell without its row: a chart's tick (keyed on the name trimmed, which is what the tick is handed)
 * or a flow's node (keyed on `cellKey`). Only a column that holds a name answers; a period is
 * spelled by each surface its own way (a tick prints `aug`, a cell `aug 2026`), so a month column
 * maps nothing.
 */
export function namedCells(
  rows: readonly Record<string, unknown>[],
  column: string,
  t: TFn,
  keyOf: (row: Record<string, unknown>, column: string) => string = (row, name) =>
    String(row[name]).trim(),
): Map<string, string> {
  const names = new Map<string, string>();
  for (const row of rows) {
    if (row[column] == null) continue;
    const named = nameLabel(row, column, t);
    if (named !== null) names.set(keyOf(row, column), named);
  }
  return names;
}

/**
 * THE WORKBOOK'S WORDS FOR THE NAMES IN A BLOCK'S CELLS (#1782). The server writes the planner's
 * rows as they are stored — in English — so the export sends the spelling the sheet prints, only
 * where it differs: a category by its id (`category.<id>`), wherever it stands, and a planner's
 * name by its column and name (`cell.<column>.<name>`). `report_workbook.py` reads the same two
 * keys the same way round.
 */
export function workbookNameWords(
  rows: readonly Record<string, unknown>[],
  t: TFn,
): Array<[string, string]> {
  const words: Array<[string, string]> = [];
  for (const row of rows) {
    for (const column of Object.keys(row)) {
      if (row[column] == null) continue;
      const named = nameLabel(row, column, t);
      const stored = String(row[column]).trim();
      if (named === null || named === stored) continue;
      const id = categoryIdOf(row, column);
      words.push([id ? `category.${id}` : `cell.${column}.${stored}`, named]);
    }
  }
  return words;
}
