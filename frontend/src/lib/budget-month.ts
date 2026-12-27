/**
 * Which month the Budgets screen is standing in, and what that month can say about itself.
 *
 * The designer's spec §9 gives the screen three states — a past month, the running month, and a
 * month ahead — and every other part of it hangs off this one: the kicker, the footer and the
 * assign bar all follow. Her build order puts it first for that reason. So it lives here as
 * a pure function over a month key and a date, testable without rendering anything.
 *
 * A MONTH KEY IS `YYYY-MM`, the same string the backend's `normalize_month_key` uses, and it is
 * compared as text. That is not a shortcut: zero-padded year-month sorts identically as text and as
 * a date, and doing it as text keeps every comparison free of the timezone question that a `Date`
 * would drag in.
 *
 * ONE THING COMES FROM DATA AND NOT FROM THE CALENDAR: whether the running month has been spent in
 * yet. Her §2 gives day 1 with nothing spent its own kicker ("a new month"), and "nothing spent" is
 * a figure, not a date.
 *
 * THERE USED TO BE A SECOND, and it is worth saying why it went. Rollover happened at the CLOSE
 * rather than at the turn of the month, so "a month that has gone by" and "a month that was closed"
 * were different facts and the kicker had to carry the date. Since B2 the balance runs on its own
 * and nothing is closed at all; her section 10 struck the foot that offered it and her section 9
 * rewrote the row it sat under — *"van de zeven rijen hangt er nu nul aan het afsluiten"*. A past
 * month is simply past.
 */

export type MonthState = "past" | "current" | "future";

/** What the month can say about itself, resolved once and read by the kicker and the gauges.
 *
 *  A PAST MONTH CARRIES NOTHING BUT ITS STATE since 10 September 2026. It used to carry the day it
 *  was closed, because the screen had a foot that offered to close and reopen one. Her section 10
 *  struck that foot entirely and her section 9 rewrote the row it sat under: *"van de zeven rijen
 *  hangt er nu nul aan het afsluiten"*. A month that has been is simply past, and the word
 *  *afgesloten* appears nowhere on this screen. */
export type MonthStanding =
  | { state: "past" }
  | { state: "current"; day: number; days: number; fresh: boolean }
  | { state: "future" };

const KEY = /^\d{4}-(0[1-9]|1[0-2])$/;

/** `YYYY-MM` for a date, in the reader's own timezone — the same reading the old board used. */
export function monthKeyOf(when: Date): string {
  return `${when.getFullYear()}-${String(when.getMonth() + 1).padStart(2, "0")}`;
}

// `monthKeyOfPeriodEnd` — the board month a dashboard period stood for — lived here for one day
// (#1255) and left with the owner's ruling that the Budgets card shows today's month only: the
// board's GET makes the month's rows, and a card following the period into the past wrote them.

/** The month `delta` months away, paging one month per step as the picker does. */
export function shiftMonthKey(monthKey: string, delta: number): string {
  assertKey(monthKey);
  const [year, month] = monthKey.split("-").map(Number) as [number, number];
  // Day 1 keeps this away from the end-of-month trap: `new Date(2026, 0, 31)` shifted a month
  // lands in March, and a picker that skips February is a picker nobody trusts again.
  const shifted = new Date(year, month - 1 + delta, 1);
  return monthKeyOf(shifted);
}

/** How many days the month holds — 28, 29, 30 or 31, leap years included. */
export function daysInMonth(monthKey: string): number {
  assertKey(monthKey);
  const [year, month] = monthKey.split("-").map(Number) as [number, number];
  return new Date(year, month, 0).getDate();
}

/** Past, running, or ahead — decided against the day it is handed, which is the installation's
 *  (`installationToday()`), never the browser's `new Date()` (#2108). */
export function monthState(monthKey: string, today: Date): MonthState {
  assertKey(monthKey);
  const now = monthKeyOf(today);
  if (monthKey < now) return "past";
  if (monthKey > now) return "future";
  return "current";
}

/**
 * The month's standing, ready to render.
 *
 * @param spent     what has been spent out of envelopes this month. Only read for the running
 *                  month, and only to tell "day 1, nothing spent yet" from "day 1, already
 *                  spending" — the two get different kickers.
 */
export function monthStanding(
  monthKey: string,
  today: Date,
  { spent = 0 }: { spent?: number } = {},
): MonthStanding {
  const state = monthState(monthKey, today);
  if (state === "past") return { state };
  if (state === "future") return { state };
  return {
    state,
    day: today.getDate(),
    days: daysInMonth(monthKey),
    // HALF A CENT, NOT ZERO. Amounts are floats (ADR-0003), so a month that has genuinely spent
    // nothing can hold a rounding crumb; the designer set the same threshold for "still €0 needed"
    // never reaching the screen. A month is new until it has spent something a reader would call
    // something.
    fresh: today.getDate() === 1 && Math.abs(spent) < 0.005,
  };
}

function assertKey(monthKey: string): void {
  if (!KEY.test(monthKey)) {
    // Loud rather than silently defaulting to today: every figure on this screen is scoped to the
    // month, so a key nobody can parse means the whole screen would answer about the wrong period.
    throw new Error(`budget month key must be YYYY-MM, got ${JSON.stringify(monthKey)}`);
  }
}
