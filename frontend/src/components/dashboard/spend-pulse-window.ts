/**
 * The day window Uitgavenpatroon draws, split off from the card so the FIGURE can be gated.
 *
 * The card fills one entry per calendar day between the period's bounds, because a day with no
 * charge has to be a measured zero rather than a missing bar. That fill carries a hard stop — a
 * corrupt range must not spin — and the stop is what this module exists to make testable: it
 * decides which days reach the card's total, and a stop that drops days silently makes the card
 * print a number that is not the period's.
 *
 * WHAT THE STOP COST BEFORE IT WAS ANCHORED (measured 2026-08-29 on the review instance, period
 * "Alles" = 1 mrt 2025 – 29 aug 2026, 547 days): the fill walked FORWARD from the first day and
 * stopped after 400, so the card printed € 44.206 where the backend holds € 59.277 over the same
 * period — € 15.071 short, the 88 days after the 400th. On a 3-year or 5-year range the 400 days
 * landed entirely BEFORE the first transaction, and the card said "nothing was spent in this
 * period" over a period holding € 59.277. Both are the same defect: the window was anchored to
 * the OLD end of the range.
 *
 * The rule now: a window always ends at the period's last day and reaches back at most `cap` days.
 * Truncation therefore drops the OLDEST days, never the newest, and `spanDays`/`shownDays` say
 * how much was dropped so the card can state it. The loop still cannot run more than `cap` times,
 * so the hard stop survives the change intact — it is now enforced by construction rather than by
 * a counter that a long-but-legitimate range could trip.
 */

/** One row as `/dashboard/daily-spend` returns it: only days that actually carry a charge. */
import { getBaseCurrency } from "@/lib/installation-region";
import { amountOf, divideMinor, minorOf, sumMinor } from "@/lib/money";

export interface DailySpendRow {
  day: string;
  /** Null when an amount that day is in a currency with no rate: withheld, not zero (#1708). */
  total: number | null;
  count: number;
}

export interface WindowDay {
  iso: string;
  date: Date;
  /** Null = the server withheld the day (#1708). Neither spend nor a day without spending. */
  total: number | null;
  count: number;
  /** After today: not "nothing spent", but "not happened yet". Drawn as nothing at all. */
  future: boolean;
}

export interface SpendWindow {
  /** The filled days, oldest first — at most `cap` of them, always ending at the period's last. */
  days: WindowDay[];
  /** How many calendar days the chosen period actually spans. */
  spanDays: number;
  /** How many of them the window carries. Equal to `spanDays` unless the cap bit. */
  shownDays: number;
  /** `shownDays < spanDays` — the card must SAY so when this is true. */
  truncated: boolean;
}

/**
 * THE STRIP'S CAP, and it is a drawing limit rather than a data one.
 *
 * One bar per day in a flex row with a 2px gap: past roughly 280 days the gaps alone exceed the
 * card's width, every bar resolves to 0px, and the row's min-content pushes its grid column wider
 * — which is how this card came to crush the Geldstroom card beside it from 631px to 397px. The
 * designer's own note for these period variants predicted it: "een raster groeit in twee
 * richtingen en duwt de kolom uit elkaar; een strip groeit alleen in dichtheid." Her answer is a
 * bucketed strip (7 bars for a week, 31 for a month, 12 for a year, `min-width:2px`) and that is
 * HER design to make — frozen here deliberately. Until it lands, the cap keeps the drawing bounded
 * and the card states what it left out.
 */
export const STRIP_DAYS = 400;

/**
 * The fill's own ceiling, well above any real ledger (~30 years) and far below a corrupt range.
 *
 * Separate from `STRIP_DAYS` on purpose: the strip is capped because of how wide a bar can be
 * drawn, and the FIGURES have no such limit — they are sums, and a sum over 547 days is as easy as
 * one over 29. Conflating the two is what made the total wrong.
 */
export const MAX_SPAN_DAYS = 11_000;

function startOfDay(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}

function isoDate(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Inclusive day count between two dates — 1 mrt to 1 mrt is one day, not zero. */
export function spanDays(from: Date, to: Date): number {
  const ms = startOfDay(to).getTime() - startOfDay(from).getTime();
  return ms < 0 ? 0 : Math.round(ms / 86_400_000) + 1;
}

/**
 * Resolve the period's bounds, falling back to the extent of the data when a bound is absent.
 *
 * `to_date` missing means "up to whatever there is", which is the newest day the rows carry —
 * NOT today: a ledger that stops in April must not report four empty months as measured zeros.
 */
export function resolveBounds(
  rows: readonly DailySpendRow[],
  filter: { from_date?: string; to_date?: string },
  now: Date,
): { from: Date; to: Date } {
  const known = rows.map((d) => new Date(`${d.day}T00:00:00`).getTime()).filter(Number.isFinite);
  const from = filter.from_date
    ? startOfDay(new Date(`${filter.from_date}T00:00:00`))
    : startOfDay(new Date(known.length ? Math.min(...known) : now.getTime()));
  const to = filter.to_date
    ? startOfDay(new Date(`${filter.to_date}T00:00:00`))
    : startOfDay(new Date(known.length ? Math.max(...known) : now.getTime()));
  return { from, to };
}

/**
 * Fill one day per calendar day, ending at `to` and reaching back at most `cap` days.
 *
 * The walk runs BACKWARDS from the newest day precisely so the cap drops the oldest days: walking
 * forward and stopping at `cap` is what let a five-year range render four hundred days that ended
 * before the first transaction. Days absent from `rows` become measured zeros; days after `now`
 * are marked `future` and the card draws no mark for them at all. A day the server withheld keeps
 * its `null`: it used to become a zero here, and then counted as a day without spending (#1708).
 */
export function buildWindow(
  rows: readonly DailySpendRow[],
  bounds: { from: Date; to: Date },
  now: Date,
  cap: number,
): SpendWindow {
  const bucket = new Map<string, { total: number | null; count: number }>();
  for (const d of rows) bucket.set(d.day, { total: d.total, count: d.count });

  const today = startOfDay(now);
  const span = spanDays(bounds.from, bounds.to);
  const out: WindowDay[] = [];
  const cursor = startOfDay(bounds.to);
  // Bounded by `cap` on one side and by `from` on the other, so neither a corrupt `from` nor a
  // corrupt `to` can make this run longer than `cap` steps.
  while (cursor >= bounds.from && out.length < cap) {
    const iso = isoDate(cursor);
    const stat = bucket.get(iso);
    out.push({
      iso,
      date: new Date(cursor),
      total: stat ? stat.total : 0,
      count: stat?.count ?? 0,
      future: cursor > today,
    });
    cursor.setDate(cursor.getDate() - 1);
  }
  out.reverse();
  return { days: out, spanDays: span, shownDays: out.length, truncated: out.length < span };
}

/**
 * WHAT A DAY OF THIS PERIOD COSTS — one definition, for both screens.
 *
 * Divides by the days that have HAPPENED, not by the days that carried a charge. A day you spent
 * nothing on is still a day, and dividing it away flatters the figure by a different amount every
 * month. The desktop card has always done it this way and said so in a comment; the phone card
 * divided by the days with spending, and on 30 August 2026 the two printed **€ 5 and € 52** for
 * the same three days of the same ledger — a factor of ten between two surfaces showing the same
 * reader the same month.
 *
 * A comment on one side is not a shared definition, which is why this is a function. Future days
 * are dropped here rather than by each caller: they have not happened, so they are neither spend
 * nor an elapsed day, and a caller that forgot to filter them would quietly divide by a month
 * that is mostly ahead of it.
 *
 * NULL WHEN AN ELAPSED DAY WAS WITHHELD (#1708), the server's `any_unmeasured` rule: an average
 * over the days that happened to be measured is a confident answer nobody could give, and the
 * withheld day divided in as a zero pulled it down. The card prints the dash. Added in minor units
 * and divided once, half away from zero, as one figure, in the base the answer names (#1850).
 */
export function perElapsedDay(
  days: readonly WindowDay[],
  base: string = getBaseCurrency(),
): number | null {
  const past = days.filter((d) => !d.future);
  if (!past.length) return 0;
  const sum = sumMinor(
    past.map((d) => (d.total === null ? null : minorOf(Math.max(0, d.total), base))),
    base,
  );
  return sum === null ? null : amountOf(divideMinor(sum, past.length));
}

/**
 * The days of a window that the ledger actually covers — at or after its first transaction.
 *
 * WHY A WINDOW CAN REACH BACK FURTHER THAN THE DATA. Every period but "Alles" is a calendar
 * shape: this week, this month, the last twelve months. `buildWindow` fills each of those days as
 * a MEASURED zero, which is right for a day you had an account and spent nothing on, and wrong
 * for a day before you had one. Divide by all of them and "average per day" stops being an
 * average and becomes a division.
 *
 * Measured on the day-one instance (one account, six transactions, 28-30 aug, EUR 156,90) the
 * same total came out as EUR 52 / 22 / 5 / 2 / 0 per day across the five periods — a factor of
 * fifty from the window alone, and at twelve months the card told the reader they spend nothing
 * per day. Through this filter all five give EUR 52, because the denominator stops being the
 * calendar and becomes the ledger.
 *
 * THE SUM DOES NOT MOVE: the days this drops all carry zero, so every total stays what it was.
 * Only the divisions and the counts change, which is the half that was making the claim.
 *
 * `null` means the ledger's start is not known — the query has not landed, or there is nothing in
 * it. Then nothing is filtered, because dropping days on a guess is the same mistake facing the
 * other way.
 */
export function coveredDays(days: readonly WindowDay[], ledgerStart: Date | null): WindowDay[] {
  if (!ledgerStart) return [...days];
  const first = isoDate(startOfDay(ledgerStart));
  return days.filter((d) => d.iso >= first);
}
