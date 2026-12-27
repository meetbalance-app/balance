/**
 * WHERE THE LEDGER BEGINS, for every period control — #765 §4.
 *
 * Three surfaces (the period hook, the dashboard page, the report preview) each derived the
 * earliest month and the "can step back" answer for themselves, and each fell back to
 * `2000-01-01` when the ledger was empty. On a fresh install that gave the *All* chip a window of
 * twenty-six years, both date fields a minimum in 2000, and a ← that walked back through empty
 * months forever, because "no earliest month" read as "no bound". The same shape `coveredDays`
 * had in #753: a window that runs further back than the ledger exists.
 *
 * ONE READING: an empty ledger begins today. There is no month before today to step into and no
 * day before today to name, so the stepper stops, the fields start at today, and *All* is today.
 * While the range is still loading it reads the same way for a frame — a control that briefly
 * cannot step is the lesser error next to one that steps into 2000.
 */
export interface LedgerDateRange {
  earliest: string | null;
}

export function ledgerBounds(
  dateRange: LedgerDateRange | undefined,
  selectedMonth: string,
  todayIso: string,
): { earliestMonth: string | null; earliestDate: string; canGoPrevMonth: boolean } {
  const earliestMonth = dateRange?.earliest ? dateRange.earliest.slice(0, 7) : null;
  const empty = dateRange !== undefined && !dateRange.earliest;
  return {
    earliestMonth,
    earliestDate: dateRange?.earliest ?? todayIso,
    canGoPrevMonth: earliestMonth ? selectedMonth > earliestMonth : !empty,
  };
}

/**
 * WHETHER A MONTH IS WHOLE (#1744): on or after the first whole month the server names for the
 * scope the figure is counted in (`useFirstWholeMonth`). `month` is "YYYY-MM" or any day of it.
 * Undefined while nobody has answered and null without a booking: neither proves a month.
 */
export function isWholeMonth(firstWhole: string | null | undefined, month: string): boolean {
  return firstWhole != null && month.slice(0, 7) >= firstWhole.slice(0, 7);
}
