import type { TemplateScope } from "./template-presets";

/**
 * THE ORDER OF HER REGISTER (§16), as pure rules — the vault draws them, this file decides them.
 *
 * Two kinds in one list: a print (an own row: a fact with a date, a window and a size) and one of
 * Balance's fourteen templates (no date, no window of its own). Sorting on a date or a period sinks
 * the templates — "een streepje is geen waarde die tussen waarden hoort te vallen" — and so does
 * any print that predates the columns and reads as a dash. The name breaks every tie, "zodat de
 * rij nooit willekeurig verspringt".
 */

export type RegisterOrigin = "all" | "own" | "balance";
export type RegisterSort = "report" | "period" | "size" | "updated";

export interface RegisterRow {
  kind: "print" | "template";
  id: string;
  name: string;
  /** The line under the name saying what it is: the report's description. */
  note: string;
  scope: TemplateScope | null;
  periodFrom: string | null;
  periodTo: string | null;
  pages: number | null;
  updatedAt: string | null;
  schedule: "previous_month" | "previous_quarter" | "previous_year" | null;
}

const collator = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });

/** The key a row sorts on, or null for a dash — and a dash sinks whichever way the arrow points. */
function keyOf(row: RegisterRow, sort: RegisterSort): string | number | null {
  switch (sort) {
    case "report":
      return row.name;
    case "period":
      return row.periodFrom;
    case "size":
      return row.pages;
    case "updated":
      return row.updatedAt;
  }
}

export function sortRegister(
  rows: readonly RegisterRow[],
  sort: RegisterSort,
  descending: boolean,
): RegisterRow[] {
  const byName = (a: RegisterRow, b: RegisterRow) => collator.compare(a.name, b.name);
  return [...rows].sort((a, b) => {
    const ka = keyOf(a, sort);
    const kb = keyOf(b, sort);
    if (ka === null && kb === null) return byName(a, b);
    if (ka === null) return 1;
    if (kb === null) return -1;
    const order =
      typeof ka === "number" && typeof kb === "number"
        ? ka - kb
        : typeof ka === "string" && typeof kb === "string"
          ? sort === "report"
            ? collator.compare(ka, kb)
            : ka < kb
              ? -1
              : ka > kb
                ? 1
                : 0
          : 0;
    if (order !== 0) return descending ? -order : order;
    return byName(a, b);
  });
}

/** The search works within the filter (§16) and reads the name and the line under it. */
export function matchesSearch(row: RegisterRow, needle: string): boolean {
  const q = needle.trim().toLocaleLowerCase();
  if (!q) return true;
  return row.name.toLocaleLowerCase().includes(q) || row.note.toLocaleLowerCase().includes(q);
}
