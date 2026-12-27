/** The installation's calendar day as an ISO "YYYY-MM-DD" string.
 *
 * ONE DEFINITION, because the backend has one too (`app/core/timezone.today_local`). A date the
 * reader states is compared against `booking_date` on the server, so the two have to mean the same
 * day — and `new Date().toISOString()` does NOT: it is UTC, so between midnight and 02:00 in
 * Amsterdam it names yesterday.
 *
 * THE INSTALLATION'S DAY, NOT THE BROWSER'S (#1799). It was read off the browser's own calendar,
 * which is the right one only while the browser sits in the installation's timezone: a New York
 * installation read from Amsterdam after 18:00 filled in tomorrow. The backend's `today_local()`
 * counts in the installation's zone, and so does this.
 */
import { getInstallationTimeZone, isoDayIn } from "./installation-region";

export function todayIso(): string {
  return isoDayIn(new Date(), getInstallationTimeZone());
}

/** The installation's day of an instant (a server stamp, a moment), "YYYY-MM-DD". For a CALENDAR
 *  date — one built from a year, a month and a day — `toIsoDate` is the reading. */
export function instantIsoDate(moment: Date): string {
  return isoDayIn(moment, getInstallationTimeZone());
}

/** The installation's today as a local-midnight `Date`, for calendar arithmetic (month starts,
 *  "the last twelve months") — the form `parseIsoDate` gives every other day. */
export function installationToday(): Date {
  const [year, month, day] = todayIso().split("-").map(Number);
  return new Date(year!, month! - 1, day!);
}
