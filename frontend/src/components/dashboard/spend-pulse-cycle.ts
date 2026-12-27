/**
 * When a weekday average is a cycle, and when it is one Friday.
 *
 * THE CLAIM THE CARD MAKES. "The busiest day: Friday · avg € 66" is not arithmetic about a period,
 * it is a statement about a HABIT — that of the seven days you spend most on this one, and that
 * this will hold next week too. Arithmetic supports it only once each weekday has come round more
 * than once; before that the "average" is the single day itself wearing the word average.
 *
 * MEASURED, NOT PICKED, and it is the same reasoning `financial_health.MIN_AVAILABLE_COMPONENTS`
 * carries: on a ledger three days old the window holds one Friday, one Saturday and one Sunday, so
 * every weekday average is its own single value, the largest of them wins, and the card names a
 * habit drawn from one instance of it. TWO is the first count at which the cycle has actually
 * repeated — a fortnight of data — and it is therefore the first value at which day one has no
 * busiest day, which is the whole point.
 *
 * THE FLOOR IS ON THE WEAKEST WEEKDAY, not on the winner. A window of ten days gives some weekdays
 * two turns and others one; naming the busiest of those compares a mean of two against a mean of
 * one, and the one has no error bar at all. The sentence waits until every weekday has been seen
 * twice, which is exactly when the comparison becomes a comparison.
 *
 * IT LIVES IN ITS OWN MODULE for the reason `spend-pulse-window.ts` gives: the arithmetic that
 * decides what a card SAYS belongs somewhere it can be measured, rather than inside the component
 * that draws it. That module is on the money guard by hand, and this one belongs beside it.
 */

/** How many times each weekday must have come round before the card may name a busiest one. */
export const WEEKDAY_MIN_TURNS = 2;

export interface BusiestWeekday {
  /** 0 = Monday, matching the card's own `(getDay() + 6) % 7`. */
  index: number;
  /** That weekday's mean over the window. */
  average: number;
}

/**
 * The busiest weekday, or `null` while the window cannot support the claim.
 *
 * `sums` and `counts` are the card's own seven-element accumulators — total spend per weekday and
 * how many times that weekday occurred among the ELAPSED days of the window. A weekday the window
 * never reached has a count of 0, which is what makes a short window fail the floor rather than
 * quietly averaging over the days it happens to hold.
 */
export function busiestWeekday(sums: number[], counts: number[]): BusiestWeekday | null {
  if (sums.length !== 7 || counts.length !== 7) return null;
  if (counts.some((n) => !Number.isFinite(n) || n < WEEKDAY_MIN_TURNS)) return null;

  let index = -1;
  let average = 0;
  for (let k = 0; k < 7; k += 1) {
    const n = counts[k] as number;
    const mean = (sums[k] as number) / n;
    if (!Number.isFinite(mean)) return null;
    if (mean > average) {
      average = mean;
      index = k;
    }
  }
  // Every weekday averaging zero is a window with no spending in it: there is no busiest day, and
  // saying "Monday" because it sorts first would be an answer where the card has none.
  return index < 0 ? null : { index, average };
}
