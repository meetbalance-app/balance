import { parseIsoDate, toIsoDate } from "@/lib/utils";
import type { CalcStep, FigureTrace } from "@/lib/types";

/**
 * One trace component: 0 when the trace has no such step (the component does not exist), null when
 * the step is there but withheld — an amount in a currency with no rate (#1349). `?? 0` read the
 * second as € 0, and every leg and total built on it looked measured.
 *
 * A trace withheld WHOLE (`result` null — the one refusal step the server sends in place of the
 * figure) carries no components at all, so there a missing step is not an absent component but an
 * unmeasured one: null, or the card draws three legs of € 0 under a dash (#1458).
 */
function component(steps: CalcStep[], op: string, withheld: boolean): number | null {
  const step = steps.find((s) => s.op === op);
  return step ? step.result : withheld ? null : 0;
}

/**
 * What the accounts that hold money hold, from the `sum_accounts` step's detail: 0 when there is no
 * account at all, null when the step or its `held` was not measured.
 */
function held(steps: CalcStep[], withheld: boolean): number | null {
  const step = steps.find((s) => s.op === "sum_accounts");
  if (!step) return withheld ? null : 0;
  // The exact amount as its decimal string (the server's `str(Money.amount)`), in the base.
  const value = step.detail?.held;
  const amount = typeof value === "string" && value.trim() !== "" ? Number(value) : NaN;
  return Number.isFinite(amount) ? amount : null;
}

/** A sum that is unknown the moment one of its parts is. */
function sumOrNull(...parts: (number | null)[]): number | null {
  let total = 0;
  for (const part of parts) {
    if (part == null) return null;
    total += part;
  }
  return total;
}

/**
 * Does the month-delta actually span the period it is labelled with?
 *
 * The delta is `net worth at period end` minus `net worth just before period start`, and the
 * second half is read from a step function: the last snapshot on or before the day before the
 * period. Usually that IS the day before, and then "this month" is complete and true — which is
 * why the date is not shown by default. Two dates in one headline is one more thing for the
 * reader to hold apart, and the phrase already carries the meaning.
 *
 * When no snapshot exists for that day — a first sync mid-month, a gap in the series — the
 * baseline is older and the same sentence becomes a change over an UNSTATED span. "+€ 1.240 this
 * month" might be five weeks. That is the case the date exists for, and there the phrase is
 * replaced rather than joined: "+€ 1.240 since 12 Jun".
 *
 * Compared against the day BEFORE `periodFrom`, because that is the baseline the endpoint asked
 * for. Comparing against `periodFrom` itself would flag every period, since the baseline is by
 * construction a day earlier. ISO `YYYY-MM-DD` orders correctly as a string compare, but the
 * day-before needs real date arithmetic across a month boundary — hence the Date round-trip.
 */
export function deltaBaselineIsOlder(
  since: string | null | undefined,
  periodFrom: string | null | undefined,
): boolean {
  if (!since || !periodFrom) return false;
  const expected = parseIsoDate(periodFrom);
  expected.setDate(expected.getDate() - 1);
  // `toIsoDate`, NOT `toISOString().slice(0, 10)` — the second reads the LOCAL date back through
  // UTC, so west of Greenwich it hands back yesterday and this would flag every period.
  return since < toIsoDate(expected);
}

/**
 * The net-worth card's THREE sub-lines (handoff v3.2, KPI zone 4), from the net-worth
 * FigureTrace's own component steps — the SAME source that feeds the headline (trace.result) and
 * the trace drawer. Nothing is recomputed from raw accounts or investments, so the three surfaces
 * cannot diverge (that was the R1 disease: one figure, three computations). The lines, under the
 * Dutch labels the handoff gives them:
 *
 *   ↳ "Rekeningen"              sum_accounts
 *   + "Beleggingen & crypto"    sum_investments + sum_crypto
 *   ± "Bezittingen − schulden"  sum_manual_assets + subtract_manual_liabilities
 *
 * Every one of the five components lands in exactly one line, so the three SUM TO THE
 * NET-WORTH FIGURE — which is the point of the split: an "assets / liabilities" pair
 * showed two of five legs and silently dropped three, so the card's own sub-lines did
 * not reconcile with its headline.
 *
 * The third line keeps `subtract_manual_liabilities` at its stored sign (≤ 0) rather
 * than flipping it, because it is a NET figure — "bezittingen minus schulden" — not a
 * magnitude owed.
 *
 * `owned` is what the reader owns, before any debt: what the accounts that hold money hold (the
 * `sum_accounts` step's `held`, before a card or a loan account owed is taken off), investments
 * and crypto, and the recorded possessions. It is what the share under the legs is taken of
 * (`volatileShareOfOwned`, INV-5). Null where the server did not say what the accounts hold.
 */
export function netWorthLegsFromTrace(trace: FigureTrace | null | undefined): {
  accounts: number | null;
  investments: number | null;
  ownedMinusOwed: number | null;
  total: number | null;
  ownedMinusOwedRecorded: number | null;
  owned: number | null;
} | null {
  const steps = trace?.steps;
  if (!steps) return null;
  const withheld = trace?.result === null;
  const by = (op: string) => component(steps, op, withheld);
  /* ZERO IS A MEASUREMENT, EMPTY IS AN ABSENCE — and this leg is the one place the two are
     routinely confused. "Assets − liabilities: € 0" is what a reader who owns a house and a
     mortgage sees before they have told the app about either, and it is indistinguishable from
     the reader whose assets happen to cancel their debts exactly. The trace already counts the
     rows behind each step, so the difference costs nothing to state. */
  const countOf = (op: string) => steps.find((step) => step.op === op)?.count ?? 0;
  const accounts = by("sum_accounts");
  const investments = sumOrNull(by("sum_investments"), by("sum_crypto"));
  const ownedMinusOwed = sumOrNull(by("sum_manual_assets"), by("subtract_manual_liabilities"));
  return {
    accounts,
    investments,
    ownedMinusOwed,
    total: sumOrNull(accounts, investments, ownedMinusOwed),
    // Nor does a withheld trace count its rows: "nothing recorded" would be a claim as well.
    ownedMinusOwedRecorded: withheld
      ? null
      : countOf("sum_manual_assets") + countOf("subtract_manual_liabilities"),
    owned: sumOrNull(held(steps, withheld), investments, by("sum_manual_assets")),
  };
}

/**
 * The card's sentence under the legs: the percentage of what the reader OWNS that sits in
 * investments and crypto (INV-5, #2825), or null where the card prints no sentence.
 *
 * It was taken of net worth, and a debt shrinks net worth without shrinking the investments: a
 * household with € 30.000 invested, € 1.000 in the bank and a € 21.000 mortgage read "300% sits
 * in investments and cryptocurrency". Taken of what is owned (`owned`, before any debt, a card or
 * a loan account owed included) it reads 97%, it can never pass 100%, and it still means
 * something when the debts outweigh everything.
 * No sentence without investments or crypto, without anything owned, or with a leg withheld.
 */
export function volatileShareOfOwned(
  legs: ReturnType<typeof netWorthLegsFromTrace>,
): number | null {
  if (legs?.investments == null || legs.owned == null) return null;
  if (legs.investments <= 0 || legs.owned <= 0) return null;
  return (legs.investments / legs.owned) * 100;
}

/**
 * The YARDSTICK under a closed month's figure — her footer sentence of 2026-08-01.
 *
 * "boven je gemiddelde maand van **+ € 1.960** over het jaar ervoor". Her reasoning: the old
 * footer answered *why is this number moving?*, and for a month that is over that is the wrong
 * question — it is not moving any more. What is left to ask is *was this a normal month?*, and
 * + € 3.140 has no scale until something says what an ordinary month looks like.
 *
 * The measurement is the mean of the MONTHLY CHANGES over the twelve months before the one being
 * shown. Snapshots arrive at whatever cadence they were taken, so a month's closing balance is
 * its LAST snapshot; the change for a month is its close minus the previous month's close. That
 * derivation makes no assumption about how often the syncs ran.
 *
 * One month against one other month is noise, which is why this is a mean over twelve rather than
 * the difference with last month — her words, and the reason there is no thirteenth row.
 *
 * Her edge: under three preceding months no average exists, and then the sentence names the first
 * measured balance instead. That one always exists, because a closing balance for the previous
 * month is what row 1 of the card is.
 */
export type MonthPace =
  | { kind: "average"; average: number; above: boolean }
  | { kind: "first"; balance: number; date: string };

export function monthPaceFromHistory(
  // `balance` is nullable since the withholding change: a day that could not be measured
  // is not a pace of zero, so such a month simply has no yardstick to offer.
  history: { date: string; balance: number | null }[] | null | undefined,
  shownMonthStart: string | null | undefined,
  // Null when withheld: a month with no measured change is judged against nothing (#1954).
  monthChange: number | null,
  // The days net worth gained a leg (`/dashboard/net-worth-entries`). A month's change that holds
  // one is an arrival, not a month of saving, and stays out of the average (#1559).
  entries?: readonly SpanEntry[] | null,
): MonthPace | null {
  if (!history?.length || !shownMonthStart) return null;
  const key = (iso: string) => iso.slice(0, 7);
  const shownKey = key(shownMonthStart);

  // One closing balance per calendar month, in order, strictly before the month on screen.
  const closes = new Map<string, { date: string; balance: number }>();
  for (const point of history) {
    if (!point?.date || key(point.date) >= shownKey) continue;
    // A CLOSE THAT COULD NOT BE MEASURED IS NOT A CLOSE. Letting it in would make the month's
    // change the distance to zero and back — two fabricated swings around one missing day, in a
    // yardstick whose whole job is to say whether this month was normal.
    if (point.balance === null || !Number.isFinite(point.balance)) continue;
    const seen = closes.get(key(point.date));
    if (!seen || point.date > seen.date)
      closes.set(key(point.date), { date: point.date, balance: point.balance });
  }
  const months = [...closes.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([, p]) => p);
  if (!months.length) return null;

  const changes: number[] = [];
  for (let i = 1; i < months.length; i++) {
    const from = months[i - 1]!.date;
    const to = months[i]!.date;
    if (entries?.some((entry) => entry.date > from && entry.date <= to)) continue;
    changes.push(months[i]!.balance - months[i - 1]!.balance);
  }
  // "Minder dan drie voorafgaande maanden en er bestaat geen gemiddelde" — three closes give two
  // changes, so three is the floor for a mean worth printing.
  if (changes.length < 3) {
    const first = months[0]!;
    return { kind: "first", balance: first.balance, date: first.date };
  }
  if (monthChange === null) return null;
  const window = changes.slice(-12);
  const average = window.reduce((sum, c) => sum + c, 0) / window.length;
  return { kind: "average", average, above: monthChange >= average };
}

/** One point of the drawn series, after the withheld days have been kept as nulls. */
export interface SpanPoint {
  date: string;
  primaryValue: number | null;
}

/** One month of `/dashboard/cashflow`, whose `net` is null when the month was unanswerable. */
export interface SpanFlow {
  month: string;
  net: number | null;
}

/** A day on which net worth gained a leg, from `/dashboard/net-worth-entries`. */
export interface SpanEntry {
  date: string;
  leg: string;
}

export interface NetWorthSpan {
  first: SpanPoint;
  last: SpanPoint;
  grown: number | null;
  paidIn: number | null;
  revalued: number | null;
  months: number;
  entry: SpanEntry | null;
  coversWindow: boolean;
}

/**
 * The twelve-month change, split into what was put in and what revalued.
 *
 * `grown = paidIn + revalued` is an identity, so two of the three are enough — but only while the
 * two terms answer for the same thing, and there are two ways they stop.
 *
 * THE POPULATIONS DIVERGE. `grown` is read off the net-worth line and `paidIn` is a sum over
 * transactions. The line counts a leg from the first day its value is known (#1559), so an account
 * linked late joins it as deep as its bookings go, where the sum starts too; but it joins with the
 * balance it held on that first day, and a leg without a dated history joins on the first reading
 * that holds it. Either way one term gains a value the other never saw. `revalued` absorbs the
 * difference under a label that says the market did it. The identity still holds, which is exactly
 * what makes it unreadable: three figures that reconcile, one describing an event that never
 * happened. Both measurements survive — the line really moved that much, that much really flowed
 * — and only their DIFFERENCE goes.
 *
 * THE SPANS DIVERGE. On any install younger than the window the series starts later than the
 * twelve months the cashflow sum covers, so a four-month `grown` sits beside a twelve-month
 * `paidIn` under a heading that names four. There is no clipping that repairs it: cashflow is
 * monthly and the series starts on a DAY, so a clipped first month still carries flow from before
 * the first reading. An approximation shown as exact is the thing this file exists to refuse, so
 * the inflow is withheld and the line's own change stands alone.
 *
 * `windowStart` is what was ASKED for; `first.date` is what came back. Their difference is the
 * whole test — the series cannot start before its own first row, so it can only fall short.
 */
export function netWorthSpan(
  measured: SpanPoint[],
  flow: SpanFlow[] | undefined,
  entries: SpanEntry[] | undefined,
  windowStart: string,
): NetWorthSpan | null {
  if (measured.length < 2 || !flow?.length) return null;
  const first = measured[0]!;
  const last = measured[measured.length - 1]!;
  /* A SUM WITH A HOLE IS A HOLE, and this block is where that rule earns its keep, because the
     failure was silent in both directions.

     `paidIn` was the dangerous one: `sum + null` is `sum + 0` in JavaScript, so a month whose
     currency had no rate contributed nothing and the total came out LOW — while `revalued` is
     derived as `grown - paidIn`, so the three figures still added up perfectly. A wrong number
     that reconciles is the hardest kind to notice.

     `grown` failed the other way: one withheld endpoint made it and `revalued` not-a-number
     while `paidIn` kept a real value, so the card printed two dashes and a figure that plainly
     did not belong to them. */
  const endpointsMeasured =
    Number.isFinite(first.primaryValue) && Number.isFinite(last.primaryValue);
  const flowMeasured = flow.every((m) => Number.isFinite(m.net));
  const coversWindow = first.date <= windowStart;
  const grown = endpointsMeasured ? last.primaryValue! - first.primaryValue! : null;
  const paidIn = flowMeasured && coversWindow ? flow.reduce((sum, m) => sum + m.net!, 0) : null;
  /* How many month-ends the line actually spans, for the micro-label above it. From the two
     ENDPOINTS rather than from the point count: a snapshot is written per day, so `pts.length`
     says 66 where the line covers four months. */
  const months =
    (Number(last.date.slice(0, 4)) - Number(first.date.slice(0, 4))) * 12 +
    (Number(last.date.slice(5, 7)) - Number(first.date.slice(5, 7))) +
    1;
  /* The EARLIEST entry inside the drawn span — the sentence names one day, and the first one is
     the day from which the remainder stopped being answerable. Entries outside the span moved a
     part of the series this line does not draw. */
  const entry =
    (entries ?? [])
      .filter((e) => e.date >= first.date && e.date <= last.date)
      .sort((a, b) => (a.date < b.date ? -1 : 1))[0] ?? null;
  return {
    first,
    last,
    grown,
    paidIn,
    revalued: grown === null || paidIn === null || entry !== null ? null : grown - paidIn,
    months,
    entry,
    coversWindow,
  };
}
