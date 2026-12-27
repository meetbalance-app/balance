/**
 * The window a scheduled send carries, spelled the way her dialog spells it (§24):
 * `augustus 2026` for a month, `K3 2026` for a quarter, `2025` for a year.
 *
 * PURE, off the two ISO dates the server stamps on a send and on the next run. The rhythm is not
 * an input: a window that opens on the first of a month and closes on the last of the same month
 * IS a month, whatever the schedule calls itself — so a row written under an older rhythm still
 * reads as what it covered.
 */

import { monthLabel } from "@/lib/utils";

type TFn = (key: string, vars?: Record<string, string | number>) => string;

function parse(iso: string): { y: number; m: number; d: number } | null {
  const parts = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!parts) return null;
  return { y: Number(parts[1]), m: Number(parts[2]), d: Number(parts[3]) };
}

function lastDayOf(y: number, m: number): number {
  return new Date(y, m, 0).getDate();
}

/** `augustus 2026` · `K3 2026` · `2025` — or the two dates as they stand, for a window that is none of those. */
export function scheduleWindowLabel(from: string, to: string, t: TFn): string {
  const a = parse(from);
  const b = parse(to);
  if (!a || !b || a.d !== 1 || b.d !== lastDayOf(b.y, b.m)) return `${from} – ${to}`;
  if (a.y === b.y && a.m === 1 && b.m === 12) return String(a.y);
  if (a.y === b.y && a.m === b.m) return `${monthLabel(from, false)} ${a.y}`;
  if (a.y === b.y && b.m - a.m === 2 && (a.m - 1) % 3 === 0) {
    return `${t("common.quarterShort", { n: (a.m - 1) / 3 + 1 })} ${a.y}`;
  }
  return `${from} – ${to}`;
}
