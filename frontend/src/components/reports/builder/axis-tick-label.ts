/**
 * THE WORD UNDER A TICK.
 *
 * A period key is spelled the way her axes spell it. F6 `as` is `1 aug · 15 aug · 31 aug`, and
 * her drawings put `mrt apr mei jun jul aug` under the bars with the year beside the block title
 * — so a month key is its short name alone, and a day key (a week is keyed on its Monday and
 * prints that day) is day and short month, in the order the reader's language writes them.
 * Measured on :3010, 13 September: every category axis printed the raw key, `2026-08` under the
 * bars of a Dutch sheet whose head read `augustus 2026`.
 *
 * NOTHING ELSE IS TOUCHED, AND NOTHING IS CUT. A year, a category, a counterparty and an account
 * name pass through whole. The formatter this replaces shortened a long name to twelve
 * characters and an ellipsis (#647 — before that it blanked it), and her §5 forbids both on
 * paper: "Afkappen mag alleen waar dezelfde tekst elders voluit staat" — the ledger under a chart
 * lists the SERIES, not the categories, so a name on the axis has no second copy. Where names do
 * not fit, recharts drops ticks rather than letters — her R7: a label may fall, the mark never
 * does.
 *
 * R13 HOLDS ON THE DAY FORM. Six of the twenty-two languages answer day + short month with
 * digits (measured 13 September: pt `15/08`, fi `15.8.`, cs and sk `15. 8.`, lt `08-15`, bg
 * `15.08`), so the result is checked and re-asked with the long month — the rule `formatDate`
 * applies, and `monthLabel` already carries it for the month form.
 */

import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { monthLabel, parseIsoDate } from "@/lib/utils";

const MONTH_KEY = /^\d{4}-(0[1-9]|1[0-2])$/;
const DAY_KEY = /^\d{4}-\d{2}-\d{2}$/;

export function axisTickLabel(value: unknown): string {
  const text = String(value ?? "").trim();
  if (MONTH_KEY.test(text)) return monthLabel(text);
  if (!DAY_KEY.test(text)) return text;
  const day = parseIsoDate(text);
  if (Number.isNaN(day.getTime())) return text;
  const locale = getActiveBcp47();
  const short = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(day);
  if (/\p{L}{2,}/u.test(short.replace(/\d/g, ""))) return short;
  return new Intl.DateTimeFormat(locale, { day: "numeric", month: "long" }).format(day);
}
