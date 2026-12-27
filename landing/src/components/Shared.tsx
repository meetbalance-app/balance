import { useEffect, useRef, useState } from 'react';

import { COPY, LOCALE_LABEL, type Copy, type Locale } from '../copy';
import { CLOUD_LEGAL_ENABLED, PRIVACY_ENABLED } from '../config';
import { BORDER, DOT, INK, INK2, INK3, SOFT, SURFACE } from '../theme';
import { HOME_URLS, IMPRESSUM_URLS, LEGAL_URLS, PRIVACY_URLS, TERMS_URLS, type LegalPage } from '../urls';

/* The chrome of the legal pages (components/Legal.tsx): their language pickers and their foot.
   The home page draws its own (page/Header.tsx, page/End.tsx) and shares `rememberLocale`. */

// Available locales are whatever copy.ts actually ships (grows as NL/DE land).
const LOCALES = Object.keys(COPY) as Locale[];

/**
 * Remember the reader's language choice.
 *
 * The locale is fixed by the URL (`/`, `/nl/`, `/de/`) so every page is prerendered and indexed on
 * its own; the switcher navigates between those URLs. The note is written only when someone clicks
 * the switcher and read only on the English root (src/main.tsx), which is the tracker-free
 * equivalent of an Accept-Language redirect.
 */
export const rememberLocale = (l: Locale) => {
  try { localStorage.setItem('balance-lang', l); } catch { /* localStorage unavailable */ }
};

/* The language switcher. The full one spells the codes out beside the other links; the phone gets
   the dropdown below. Both stay within their own page family, so switching language on /privacy/
   lands on /nl/privacy/ rather than the home page. */
export function LocaleSwitcher({ locale, onPick, urls }: { locale: Locale; onPick: (l: Locale) => void; urls: Record<Locale, string> }) {
  if (LOCALES.length < 2) return null;
  return (
    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 13.5, fontWeight: 500 }}>
      {LOCALES.map((l, i) => (
        <span key={l} style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          {i > 0 && <span style={{ color: DOT }}>·</span>}
          <a className="lnk" href={urls[l]} hrefLang={l} data-umami-event="language-switch" data-umami-event-lang={l} onClick={() => onPick(l)} aria-current={locale === l ? 'page' : undefined}
            style={{ color: locale === l ? INK : undefined, fontWeight: locale === l ? 700 : 500 }}>
            {LOCALE_LABEL[l]}
          </a>
        </span>
      ))}
    </div>
  );
}

/* THE PHONE'S LANGUAGE PICKER. Three codes side by side is right in a wide header, where they sit
   among other links; on a phone they are the widest thing in a bar that has room for three glyphs,
   and the two a reader is NOT using are noise. So the phone gets a dropdown: the current language,
   and the others one tap away.

   STILL REAL LINKS. Every option is an `<a href>` with its own `hrefLang`, exactly as in the wide
   nav — a menu that navigated with `onChange` would take the crawlable alternates away on the only
   layout most readers see. `.nav-links` stays in the DOM when it is hidden, so the alternates are
   in the markup twice and `check_landing_links.mjs` reads both. */
export function LocaleDropdown({ locale, onPick, urls }: { locale: Locale; onPick: (l: Locale) => void; urls: Record<Locale, string> }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', away);
    document.addEventListener('keydown', esc);
    return () => {
      document.removeEventListener('mousedown', away);
      document.removeEventListener('keydown', esc);
    };
  }, [open]);

  if (LOCALES.length < 2) return null;

  return (
    <div ref={box} style={{ position: 'relative', display: 'inline-flex' }}>
      <button type="button" className="lnk" onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu" aria-expanded={open} aria-label={LOCALE_LABEL[locale]}
        style={{
          display: 'inline-flex', alignItems: 'center', gap: 3, padding: '3px 2px',
          background: 'none', border: 0, font: `700 13px 'Hanken Grotesk'`, color: INK, cursor: 'pointer',
        }}>
        {LOCALE_LABEL[locale]}
        <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"
          style={{ transform: open ? 'rotate(180deg)' : undefined, transition: 'transform .15s ease' }}><path d="M6 9l6 6 6-6" /></svg>
      </button>
      {open && (
        <div role="menu" style={{
          position: 'absolute', top: 'calc(100% + 8px)', right: 0, minWidth: 92, padding: 4,
          background: SURFACE, border: `1px solid ${BORDER}`, borderRadius: 12,
          boxShadow: '0 10px 30px rgba(40,36,28,.13)', zIndex: 60,
        }}>
          {LOCALES.map((l) => (
            <a key={l} role="menuitem" className="lnk" href={urls[l]} hrefLang={l} data-umami-event="language-switch" data-umami-event-lang={l}
              onClick={() => onPick(l)} aria-current={locale === l ? 'page' : undefined}
              style={{
                display: 'block', padding: '7px 10px', borderRadius: 8, fontSize: 13.5,
                fontWeight: locale === l ? 700 : 600, color: locale === l ? INK : INK2,
                background: locale === l ? SOFT : undefined,
              }}>
              {LOCALE_LABEL[l]}
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * The foot of a legal page: the licence line and the legal pages on the left, the way to the
 * features and the code on the right, then the three languages.
 *
 * THE LEGAL LINKS ARE BEHIND THEIR SWITCHES (config.ts): privacy behind `PRIVACY_ENABLED`, the terms
 * and the imprint behind `CLOUD_LEGAL_ENABLED`, and so are the pages behind them: vite.config.ts
 * builds each only while its switch is on, so no link here points at a page that is not there, and
 * no page is there that this foot does not name (#487). The home page's foot does the same.
 */
export function Foot({ locale, copy, page }: { locale: Locale; copy: Copy; page: LegalPage }) {
  const row = { display: 'flex', alignItems: 'center', gap: 20, flexWrap: 'wrap' } as const;
  return (
    <footer className="legal-foot" style={{ ...row, justifyContent: 'space-between', margin: '0 96px', padding: '26px 0 56px', borderTop: `1px solid ${BORDER}`, fontSize: 13.5, color: INK3 }}>
      <span style={row}>
        {copy.footerLegal}
        {PRIVACY_ENABLED && (
          <a className="lnk" href={PRIVACY_URLS[locale]} aria-current={page === 'privacy' ? 'page' : undefined}>{copy.legal.privacy}</a>
        )}
        {CLOUD_LEGAL_ENABLED && (
          <>
            <a className="lnk" href={TERMS_URLS[locale]} aria-current={page === 'terms' ? 'page' : undefined}>{copy.legal.terms}</a>
            <a className="lnk" href={IMPRESSUM_URLS[locale]} aria-current={page === 'impressum' ? 'page' : undefined}>{copy.legal.impressum}</a>
          </>
        )}
      </span>
      <span style={row}>
        <a className="lnk" href={`${HOME_URLS[locale]}#features`}>{copy.nav.features}</a>
        <a className="lnk" href="https://github.com/meetbalance-app/balance" target="_blank" rel="noopener noreferrer" data-umami-event="github">GitHub</a>
        <LocaleSwitcher locale={locale} onPick={rememberLocale} urls={LEGAL_URLS[page]} />
      </span>
    </footer>
  );
}
