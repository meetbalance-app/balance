/* ─── The Cloud's prices per currency (#1797) ──────────────────────────────────
   The owner's prices of 30 September 2026: round, fixed, never converted at the moment of a visit.
   These are the figures a page SHOWS; what a customer pays is the checkout's (#1802). */

import type { Locale } from './copy';

export type Currency = 'EUR' | 'USD' | 'GBP';

/** In the switch's order. */
export const CURRENCIES: Currency[] = ['EUR', 'USD', 'GBP'];

const PRICES: Record<Currency, { symbol: string; year: number; month: number }> = {
  EUR: { symbol: '€', year: 69, month: 7.99 },
  USD: { symbol: '$', year: 69, month: 7.99 },
  GBP: { symbol: '£', year: 59, month: 6.99 },
};

/** The currency's sign, as the switch shows it. */
export const symbolOf = (c: Currency) => PRICES[c].symbol;

/** An amount the way the English page writes it: the sign against the figure, a point for the decimals. */
const amountIn = (c: Currency, n: number, decimals = 0) =>
  `${PRICES[c].symbol}${n.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`;

/** The Cloud's two prices in one currency. */
export function cloudPrices(c: Currency) {
  const { year, month } = PRICES[c];
  return {
    year: amountIn(c, year),
    month: amountIn(c, month, 2),
  };
}

/** THE CURRENCY FOLLOWS THE PAGE (the owner, 30 September 2026, evening, #1857): the English page
    is in dollars, the Dutch and German pages in euros. Not the browser language, and not a choice
    kept from an earlier visit. The switch on the English page changes the PRICES only (the owner,
    1 October 2026, #1877) — every other amount on the page stays
    in the page's own currency — and only for this visit, so a reload, or a language chosen again,
    opens on the page's own currency. The prerender renders through this too, so the static English
    HTML carries dollars. Never an IP address. `scripts/check_landing_render.mjs` holds each page to it. */
export function currencyForPage(locale: Locale): Currency {
  return locale === 'en' ? 'USD' : 'EUR';
}
