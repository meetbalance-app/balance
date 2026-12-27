import { useEffect, useSyncExternalStore } from "react";

import { formatMonthLabel } from "@/lib/utils";

/**
 * THE PERIOD THE SCREEN IS SHOWING, for what opens over a screen rather than on it (#1078, F6).
 *
 * Her answer of 20 September 2026 on one account's balance line: it follows the app's own period
 * picker and has no choice of its own, because a card with a period of its own gives two answers
 * to "which period am I looking at" on one screen — one period vocabulary per product — and the
 * fixed ninety days go. The accounts panel is mounted by the header on every screen, beside the
 * page rather than inside it, so the period cannot reach it as a prop. The screen that owns a
 * period picker publishes what the picker resolves to here, and the account card reads it.
 */
interface ScreenPeriod {
  /** First day, ISO. Absent when the screen shows everything — the transaction list's All time. */
  from_date?: string;
  /** Last day, ISO. Absent means today. */
  to_date?: string;
  /** What the screen's picker calls it; the line's caption says the same words. */
  label: string;
}

let published: ScreenPeriod | null = null;
const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function publish(next: ScreenPeriod | null): void {
  published = next;
  for (const listener of listeners) listener();
}

/** A screen with a period picker hands over what it resolves to, and takes it back when it goes. */
export function usePublishScreenPeriod({ from_date, to_date, label }: ScreenPeriod): void {
  useEffect(() => {
    const mine: ScreenPeriod = { from_date, to_date, label };
    publish(mine);
    return () => {
      // Only its own: the next screen may have published before this one's cleanup runs.
      if (published === mine) publish(null);
    };
  }, [from_date, to_date, label]);
}

/** The period of the screen underneath, or null on a screen without a picker. */
export function useScreenPeriod(): ScreenPeriod | null {
  return useSyncExternalStore(
    subscribe,
    () => published,
    () => null,
  );
}

/** The balance-trend route's ceiling on `?days=` (`le=730`). */
const ROUTE_MAX_DAYS = 730;

/**
 * WHAT ONE ACCOUNT'S LINE ASKS FOR AND KEEPS. The route counts back from today, so a period that
 * ended in August asks from its first day to today and the caller drops the days after its last;
 * a period longer than the route's two years starts where the route stops. On a screen with no
 * picker it is this month so far — the period the board opens on.
 */
export function trendWindow(
  period: ScreenPeriod | null,
  today: string,
): { days: number; from: string | null; to: string; label: string } {
  const from = period ? (period.from_date ?? null) : `${today.slice(0, 7)}-01`;
  const to = period?.to_date && period.to_date < today ? period.to_date : today;
  const back = from === null ? ROUTE_MAX_DAYS : daysBetween(from, today);
  return {
    days: Math.min(ROUTE_MAX_DAYS, Math.max(2, back)),
    from,
    to,
    label: period?.label ?? formatMonthLabel(today.slice(0, 7)),
  };
}

/** Whole calendar days from one ISO date to another, read as dates rather than instants. */
function daysBetween(from: string, to: string): number {
  const day = (iso: string) =>
    Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10)));
  return Math.round((day(to) - day(from)) / 86_400_000);
}
