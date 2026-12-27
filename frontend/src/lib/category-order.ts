import type { CategoryRead } from "@/lib/types";

/**
 * THE READER'S ORDER, read the way the server reads it: `(sort_order, name)` with nulls last, the
 * order the budget board draws its envelopes in and auto-assign funds them in (#1078, F54). One
 * comparator, so the Categories settings screen and the board cannot disagree about which comes
 * first. A category nobody placed has no number and falls through to its stored name, compared
 * code unit by code unit rather than by locale, as the API sorts it — so a list nobody has
 * reordered reads exactly as it always did.
 */
export function byReaderOrder(a: CategoryRead, b: CategoryRead): number {
  const x = a.sort_order ?? null;
  const y = b.sort_order ?? null;
  if (x !== y) {
    if (x === null) return 1;
    if (y === null) return -1;
    return x - y;
  }
  return a.name < b.name ? -1 : a.name > b.name ? 1 : 0;
}

/** What the Categories panel draws, as ids: its heads, the children under each, and the rest. */
export interface PanelOrder {
  heads: string[];
  children: ReadonlyMap<string, string[]>;
  loose: string[];
}

/**
 * THE WHOLE ORDER, as `POST /categories/reorder` takes it: each head followed by its own children,
 * then the categories without a head. Always the whole list and never one move — the route writes
 * position in the list, so one id alone would be renumbered from 0 and lifted above the rest.
 */
export function flatOrder({ heads, children, loose }: PanelOrder): string[] {
  return [...heads.flatMap((head) => [head, ...(children.get(head) ?? [])]), ...loose];
}

/** `list` with `id` taken out and put back where `target` stands; null when nothing would move. */
export function moveTo(list: readonly string[], id: string, target: string): string[] | null {
  const from = list.indexOf(id);
  const to = list.indexOf(target);
  if (from < 0 || to < 0 || from === to) return null;
  const next = list.filter((item) => item !== id);
  next.splice(to, 0, id);
  return next;
}
