/**
 * THE SAME DAYS, SAID (#1568, her answer of 26 September 2026). In the running month every base
 * month counts from the 1st to today's day (the server's `through_day`, the KPI band's window),
 * and a line that names such a month names that bound too: "than in August up to the 15th",
 * "September 2025 up to the 15th: €450". The masthead and the line over the years chart share it.
 */
import { daysInMonth } from "@/lib/budget-month";
import { getActiveLanguageTag } from "@/lib/i18n/runtime";

/** English marks an ordinal by how its number ends: 1st, 2nd, 3rd, 4th, 11th, 22nd. */
const ENGLISH_MARK: Record<string, string> = { one: "st", two: "nd", few: "rd" };

/**
 * The day to put into the message, or null where there is no bound to name: a past month
 * (`throughDay` null), which is whole and so is everything it is set against, and a base month no
 * longer than that day, which the same rule counts whole ("all of a shorter month").
 *
 * The day goes in bare, and each language writes its own mark around it in the message ("t/m de
 * {day}e", "bis zum {day}."). English cannot, since its mark depends on the number, so it gets the
 * mark here.
 */
export function boundDay(throughDay: number | null | undefined, baseMonth: string): string | null {
  if (throughDay == null || throughDay >= daysInMonth(baseMonth)) return null;
  const bcp47 = getActiveLanguageTag();
  if (!bcp47.startsWith("en")) return String(throughDay);
  const rule = new Intl.PluralRules(bcp47, { type: "ordinal" }).select(throughDay);
  return `${throughDay}${ENGLISH_MARK[rule] ?? "th"}`;
}
