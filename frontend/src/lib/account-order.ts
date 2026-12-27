import type { AccountRead } from "@/lib/types";

/**
 * THE READER'S ORDER FOR ACCOUNTS (#1078, F40): `sort_order` first, the accounts nobody placed
 * after them, and the name between those — compared the way the accounts panel always compared
 * it, so a panel nobody has reordered reads exactly as it did. The server sorts the same way
 * (`GET /accounts`), with the name compared as SQLite compares it; the two can differ only among
 * accounts nobody placed, and the panel gives every one of them a number on its first move.
 */
export function byAccountOrder(a: AccountRead, b: AccountRead): number {
  const x = a.sort_order ?? null;
  const y = b.sort_order ?? null;
  if (x !== y) {
    if (x === null) return 1;
    if (y === null) return -1;
    return x - y;
  }
  return a.name.localeCompare(b.name);
}

/**
 * WHAT THE ACCOUNTS PANEL DRAWS, as ids and as `POST /accounts/reorder` takes it: the bank
 * accounts, then the manual ones, each group in the reader's order. Always the whole list and never
 * one move: the route writes position in the list, so one group alone would be numbered from 0
 * over the other.
 */
export function panelOrder(accounts: readonly AccountRead[]): string[] {
  const sorted = [...accounts].sort(byAccountOrder);
  return [...sorted.filter((a) => !a.is_manual), ...sorted.filter((a) => a.is_manual)].map(
    (a) => a.id,
  );
}

/**
 * `order` with one group's ids put in the sequence `group` gives them, every other id where it
 * stood. A move never leaves its group, so the group's places stay where they were and only who
 * stands in them changes.
 */
export function withGroupOrder(order: readonly string[], group: readonly string[]): string[] {
  const members = new Set(group);
  let next = 0;
  return order.map((id) => (members.has(id) ? (group[next++] ?? id) : id));
}
