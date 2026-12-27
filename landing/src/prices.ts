/* ─── The Cloud's prices per currency (#1797) ──────────────────────────────────
   The owner's prices of 30 September 2026: round, fixed, never converted at the moment of a visit.
   Everything shown under them — the monthly equivalent of the yearly price, and what paying yearly
   saves — is derived here from the two prices, so a price that changes cannot leave a stale
   percentage behind: £59 against twelve times £6.99 is about 30%, not the 28% of € and $. These are
   the figures a page SHOWS; what a customer pays is the checkout's (#1802). */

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
export const amountIn = (c: Currency, n: number, decimals = 0) =>
  `${PRICES[c].symbol}${n.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`;

/** What the price column shows for one currency. */
export function cloudPrices(c: Currency) {
  const { year, month } = PRICES[c];
  return {
    year: amountIn(c, year),
    perMonthYearly: amountIn(c, year / 12, 2),
    month: amountIn(c, month, 2),
    /** "about N%": the share of twelve monthly payments that the yearly price leaves out. */
    saves: Math.round((1 - year / (12 * month)) * 100),
  };
}

/** THE CURRENCY FOLLOWS THE PAGE (the owner, 30 September 2026, evening, #1857): the English page
    is in dollars, the Dutch and German pages in euros. Not the browser language, and not a choice
    kept from an earlier visit. The switch on the English page changes the PRICES only (the owner,
    1 October 2026, #1877) — every other amount on the page, the hero's and the story cards', stays
    in the page's own currency — and only for this visit, so a reload, or a language chosen again,
    opens on the page's own currency. The prerender renders through this too, so the static English
    HTML carries dollars. Never an IP address. `scripts/check_landing_render.mjs` holds each page to it. */
export function currencyForPage(locale: Locale): Currency {
  return locale === 'en' ? 'USD' : 'EUR';
}

/** THE ROUTE A CLOUD CUSTOMER PAYS THROUGH, and the payment line at the prices names it (#1888).
    The owner's decision in #1802: a customer in the EU pays on the EU route, a customer outside
    it by card, in any currency — euros included. The EU route pays through Stripe, which the
    owner's decision of 25 October 2026 put in place of Mollie. So the line follows the reader's
    COUNTRY, never the currency the switch shows. The landing does not know the country: its pages
    are static, they ask the server nothing, and no IP address is consulted (as for the currency,
    above). Until something hands one in, the page's language decides, the way it decides the
    page's own currency — English by card, Dutch and German on the EU route — and a currency
    chosen by hand changes nothing. `country` (ISO 3166-1 alpha-2) is the seam a known country
    plugs into, and it wins over the language. `scripts/check_landing_render.mjs` holds both. */
export type PaymentRoute = 'eu' | 'card';

/** The 27 member states of the EU. Not the EEA: Norway, Iceland and Liechtenstein pay by card, as do
    the UK and Switzerland. */
const EU_COUNTRIES = new Set([
  'AT', 'BE', 'BG', 'CY', 'CZ', 'DE', 'DK', 'EE', 'ES', 'FI', 'FR', 'GR', 'HR', 'HU',
  'IE', 'IT', 'LT', 'LU', 'LV', 'MT', 'NL', 'PL', 'PT', 'RO', 'SE', 'SI', 'SK',
]);

export function paymentRoute(locale: Locale, country?: string): PaymentRoute {
  if (country) return EU_COUNTRIES.has(country.toUpperCase()) ? 'eu' : 'card';
  return currencyForPage(locale) === 'EUR' ? 'eu' : 'card';
}

/** THE BOARD THAT CANNOT BE MADE HONESTLY YET, and the board it borrows until it can. The board under
    the hero is a capture of the live demo (`scripts/capture-board.mjs`), one per page: the English
    page shows the American household's board in dollars whatever the switch shows, since the switch
    changes the prices only (#1877). The capture writes it as `board-en-usd.webp`; until that file is
    in public/screenshots the English page shows the euro board. When it lands,
    `scripts/check_landing_render.mjs` asks for the USD line here to go.
    @public */
export const BOARD_STAND_IN: Partial<Record<Currency, Currency>> = {};

/** The board under the hero: the dollar board on the English page, whatever currency its switch
    shows; Dutch and German keep their own, which are always in euros. */
export function boardImage(locale: Locale): string {
  return locale === 'en' ? `/screenshots/board-en-${(BOARD_STAND_IN.USD ?? 'USD').toLowerCase()}.webp` : `/screenshots/board-${locale}.webp`;
}
