/**
 * THE PREVIOUS PERIOD, the planner's `_comparison_window` for `previous_period` (the owner,
 * 9 November 2026): the period shifted back by the fewest whole calendar months that end it before
 * the period starts, so it never overlaps the period. A whole month reads against the month before
 * (#2752); 1 – 7 August against 1 – 7 July, a day the earlier month lacks taking its last day, so
 * 29 – 31 March reads against February's last day (#2766); a pay period, 25 October – 24 November,
 * against 25 September – 24 October; 25 December – 5 January against 25 November – 5 December;
 * 15 July – 15 September against 15 April – 15 June. Whole months, from the 1st to a month's last
 * day, end on the last day of the earlier span, so a quarter reads against the quarter before and a
 * year against the year before.
 *
 * ISO dates in and out, in whole numbers only: no `Date`, so no time zone can move a day.
 * Null for a date that is not `YYYY-MM-DD`.
 */
const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;

const daysIn = (year: number, month: number) =>
  month === 2
    ? (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0
      ? 29
      : 28
    : [4, 6, 9, 11].includes(month)
      ? 30
      : 31;

const iso = (year: number, month: number, day: number) =>
  `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;

export function previousPeriodOf(
  fromDate: string,
  toDate: string,
): { fromDate: string; toDate: string } | null {
  const from = ISO_DATE.exec(fromDate);
  const to = ISO_DATE.exec(toDate);
  if (!from || !to) return null;
  const [fy, fm, fd] = from.slice(1).map(Number) as [number, number, number];
  const [ty, tm, td] = to.slice(1).map(Number) as [number, number, number];
  const whole = fd === 1 && td === daysIn(ty, tm);
  const earlier = (year: number, month: number, day: number, months: number) => {
    const index = year * 12 + month - 1 - months;
    const y = Math.floor(index / 12);
    const m = index - y * 12 + 1;
    return iso(
      y,
      m,
      whole && day === daysIn(year, month) ? daysIn(y, m) : Math.min(day, daysIn(y, m)),
    );
  };
  /* At most the months the period touches: shifted that far, it always ends before it. */
  for (let months = 1; ; months += 1) {
    const prevTo = earlier(ty, tm, td, months);
    if (prevTo < fromDate) return { fromDate: earlier(fy, fm, fd, months), toDate: prevTo };
  }
}
