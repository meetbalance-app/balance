/* Amounts and dates as the page's reader writes them. The English page is American and in dollars,
   the Dutch and German pages are in euros (`currencyForPage`), and German puts the sign last. */

import type { Locale } from '../copy';
import { currencyForPage, symbolOf } from '../prices';

export const INTL: Record<Locale, string> = { en: 'en-US', nl: 'nl-NL', de: 'de-DE' };

export interface Money {
  whole: (n: number) => string;
  cents: (n: number) => string;
  /** A day of this month: "Oct 9", "9 okt", "9. Okt.". */
  date: (day: number) => string;
  days: number;
  month: string;
  /** Monday is 0. */
  firstWeekday: number;
}

export function moneyFor(locale: Locale, now = new Date()): Money {
  const sign = symbolOf(currencyForPage(locale));
  const digits = (n: number) => new Intl.NumberFormat(INTL[locale], { minimumFractionDigits: n, maximumFractionDigits: n });
  const [whole, cents] = [digits(0), digits(2)];
  const dress = (text: string, n: number) => `${n < 0 ? '−' : ''}${locale === 'de' ? `${text}\u00a0${sign}` : `${sign}${text}`}`;
  const day = new Intl.DateTimeFormat(INTL[locale], { day: 'numeric', month: 'short' });
  const [year, month] = [now.getFullYear(), now.getMonth()];
  return {
    whole: (n) => dress(whole.format(Math.abs(Math.round(n))), Math.round(n)),
    cents: (n) => dress(cents.format(Math.abs(n)), n),
    date: (d) => day.format(new Date(year, month, d)),
    days: new Date(year, month + 1, 0).getDate(),
    month: now.toLocaleDateString(INTL[locale], { month: 'long' }),
    firstWeekday: (new Date(year, month, 1).getDay() + 6) % 7,
  };
}

export const fill = (text: string, vars: Record<string, string | number>) => text.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? ''));
