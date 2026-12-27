import type { Locale } from './copy';

/* The reader's language lives in the URL path and nowhere else — no cookie, no query
   string — so a link from one landing page to another IS the language handoff. Every
   cross-page href is built from these maps with the current page's locale; a literal
   "/founding/" or "/" hands a Dutch or German reader the English page, and
   scripts/check_landing_links.mjs fails on one. The language switchers link ACROSS
   locales on purpose and say so with hreflang. Each URL is its own prerendered entry
   (vite.config.ts, scripts/prerender.mjs): add a page family here and there together. */
export const HOME_URLS: Record<Locale, string> = { en: '/', nl: '/nl/', de: '/de/' };
export const FOUNDING_URLS: Record<Locale, string> = {
  en: '/founding/',
  nl: '/founding/nl/',
  de: '/founding/de/',
};

/* The live demo holds two households (#1822): the English page opens the American one, in dollars,
   and the Dutch and German pages the Dutch one. The demo's own server keeps the choice in a cookie,
   so the query only has to be on the first link a reader follows. */
export const DEMO_URLS: Record<Locale, string> = {
  en: 'https://demo.meetbalance.app/?household=us',
  nl: 'https://demo.meetbalance.app/?household=nl',
  de: 'https://demo.meetbalance.app/?household=nl',
};

/* The legal pages (#487). They exist per locale the way every other family does, so switching
   language on /privacy/ lands on /nl/privacy/ rather than the home page — but nothing links to a
   page and nothing builds it until its switch (config.ts) is true: PRIVACY_ENABLED for the privacy
   page, CLOUD_LEGAL_ENABLED for the terms and the imprint. Their text is English on every
   locale for now (legal.ts); the chrome around it follows the URL, as everywhere else. */
export type LegalPage = 'privacy' | 'terms' | 'impressum';
export const PRIVACY_URLS: Record<Locale, string> = {
  en: '/privacy/',
  nl: '/nl/privacy/',
  de: '/de/privacy/',
};
export const TERMS_URLS: Record<Locale, string> = {
  en: '/terms/',
  nl: '/nl/terms/',
  de: '/de/terms/',
};
export const IMPRESSUM_URLS: Record<Locale, string> = {
  en: '/impressum/',
  nl: '/nl/impressum/',
  de: '/de/impressum/',
};
export const LEGAL_URLS: Record<LegalPage, Record<Locale, string>> = {
  privacy: PRIVACY_URLS,
  terms: TERMS_URLS,
  impressum: IMPRESSUM_URLS,
};

/** Every page family by name: what a language switcher links across (components/Shared.tsx). */
export const PAGE_URLS = { home: HOME_URLS, founding: FOUNDING_URLS, ...LEGAL_URLS };
