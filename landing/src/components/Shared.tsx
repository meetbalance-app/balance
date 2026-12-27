import { useEffect, useRef, useState } from 'react';

import { Arrow, Lockup, Mark } from '../Brand';
import { COPY, LOCALE_LABEL, type Copy, type Locale } from '../copy';
import { CLOUD_LEGAL_ENABLED, PRIVACY_ENABLED, REPO_PUBLIC } from '../config';
import {
  BAND, BAND_GOLD, BAND_INK, BAND_MARK, BAND_MUTED, BG, BORDER, BORDER_STRONG, DOT, INK, INK2, INK3,
  SERIF_DISPLAY, SOFT, SURFACE, TINT,
} from '../theme';
import {
  FOUNDING_URLS, HOME_URLS, IMPRESSUM_URLS, PAGE_URLS, PRIVACY_URLS, TERMS_URLS, type LegalPage,
} from '../urls';

/**
 * What the home page and the founding page must render IDENTICALLY.
 *
 * The founding page's revision of 8 September makes it "a normal page of the landing": the same
 * 66px header, the same footer, the same 1440 grid with 96px margins, and the two contribution
 * tiers in the price form the pricing section already uses. Every one of those existed only
 * inside `App.tsx`, so the founding page had grown its own — its own header with a `← Home` link,
 * its own centred footer, its own bordered tier cards.
 *
 * THE ALTERNATIVE WAS A SECOND COPY, and this file exists because that alternative has already
 * been paid for once: `theme.ts` carries a note about the landing keeping its own rendition of
 * Linnen until it measured dE 8.67 away from the app's. Two headers drift the same way, and the
 * page they drift on is the one that asks for money.
 */

// Available locales are whatever copy.ts actually ships (grows as NL/DE land).
const LOCALES = Object.keys(COPY) as Locale[];

const GITHUB_PATH =
  'M12 2C6.5 2 2 6.6 2 12.2c0 4.5 2.9 8.3 6.8 9.6.5.1.7-.2.7-.5v-1.7c-2.8.6-3.4-1.2-3.4-1.2-.5-1.2-1.1-1.5-1.1-1.5-.9-.6.1-.6.1-.6 1 .1 1.5 1 1.5 1 .9 1.5 2.3 1.1 2.9.8.1-.7.3-1.1.6-1.4-2.2-.3-4.6-1.1-4.6-5 0-1.1.4-2 1-2.7-.1-.3-.4-1.3.1-2.7 0 0 .8-.3 2.7 1a9.3 9.3 0 0 1 5 0c1.9-1.3 2.7-1 2.7-1 .5 1.4.2 2.4.1 2.7.6.7 1 1.6 1 2.7 0 3.9-2.3 4.7-4.6 5 .4.3.7.9.7 1.9v2.8c0 .3.2.6.7.5A10 10 0 0 0 22 12.2C22 6.6 17.5 2 12 2z';

/** The phone nav's founding glyph. */
const SPARK_PATH = 'M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z';

type Nav = Copy['nav'];

/** Which page the reader is standing on, so the header and the footer can say so. The legal pages
    draw their own bar (components/Legal.tsx) and share this foot. */
export type ChromePage = 'home' | 'founding' | LegalPage;

/**
 * Where the section links point.
 *
 * On the home page the four section links are bare fragments; on the founding page they have to
 * carry BOTH the page and the reader's language — `/nl/#pricing`, never `/#pricing`, which would
 * hand a Dutch reader the English page at the first click. `scripts/check_landing_links.mjs`
 * fails a build that gets this wrong, and it exists because every cross-page link in `landing/src`
 * once did (#818).
 */
const homeHref = (page: ChromePage, locale: Locale, hash: string) =>
  page === 'home' ? hash : `${HOME_URLS[locale]}${hash}`;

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

/* The language switcher, in both navs. The full one spells the codes out beside the other links;
   the phone gets the dropdown below. Both stay within their own page family, so switching
   language on /founding/ lands on /founding/nl/ rather than the home page. */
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
 * The header, 66px, sticky, on the page's own 96px margins.
 *
 * `active` is the only thing that differs between the two pages: the item for the page you are on
 * goes to ink at weight 500 while the rest stay at `.lnk`'s #574E42 400. It is still a link and
 * still carries `aria-current`, so a reader who taps it lands where they already are rather than
 * on nothing.
 */
export function Header({ locale, nav, page, onPickLocale }: {
  locale: Locale; nav: Nav; page: ChromePage; onPickLocale: (l: Locale) => void;
}) {
  const here = { color: INK, fontWeight: 500 };
  const urls = PAGE_URLS[page];
  return (
    <header style={{ position: 'sticky', top: 0, zIndex: 50, height: 66, background: 'rgba(243,240,236,.82)', backdropFilter: 'blur(12px)', WebkitBackdropFilter: 'blur(12px)', borderBottom: `1px solid ${BORDER}`, display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0 96px' }}>
      <a href={page === 'home' ? '#' : HOME_URLS[locale]} style={{ display: 'flex' }}><Lockup size={23} /></a>
      <div className="nav-links" style={{ display: 'flex', alignItems: 'center', gap: 30, fontSize: 15 }}>
        {/* The statement story first (the owner, 11 October 2026), then How it works (the three questions
            now stand under the board, 11 October 2026, and keep `#questions` for the hero's hint), then How
            it works — which lands on the first story, bank sync, since the section of that name left
            the page (owner, 24 September 2026). */}
        <a className="lnk" href={homeHref(page, locale, '#untangled')}>{nav.untangled}</a>
        <a className="lnk" href={homeHref(page, locale, '#how')}>{nav.how}</a>
        <a className="lnk" href={homeHref(page, locale, '#features')}>{nav.features}</a>
        <a className="lnk" href={homeHref(page, locale, '#pricing')}>{nav.pricing}</a>
        <a className="lnk" href={FOUNDING_URLS[locale]} aria-current={page === 'founding' ? 'page' : undefined}
          style={page === 'founding' ? here : undefined}>{nav.founding}</a>
        {/* The repository's links stand only while it is public (REPO_PUBLIC, config.ts): until
            then its address answers 404 (launch audit L-addenda-github). */}
        {REPO_PUBLIC && (
          <>
            <span style={{ width: 1, height: 20, background: BORDER_STRONG }} />
            <a className="lnk" href="https://github.com/meetbalance-app/balance" target="_blank" rel="noopener noreferrer" data-umami-event="github" style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d={GITHUB_PATH} /></svg>GitHub
            </a>
          </>
        )}
        {LOCALES.length > 1 && (
          <>
            <span style={{ width: 1, height: 20, background: BORDER_STRONG }} />
            <LocaleSwitcher locale={locale} onPick={onPickLocale} urls={urls} />
          </>
        )}
      </div>

      {/* THE PHONE NAV. `.nav-links` is hidden below 900px because five section links plus
          GitHub plus the language codes do not fit — but that took the founding page, the
          repository and the language switch away with them, and those three are the only
          header items a reader on a phone actually needs. They come back as glyphs: the
          language codes stay as text, because two letters ARE the icon for a language and a
          globe would say less. */}
      <div className="nav-compact" style={{ gap: 16 }}>
        <a className="lnk" href={FOUNDING_URLS[locale]} aria-label={nav.founding} title={nav.founding}
          aria-current={page === 'founding' ? 'page' : undefined}
          style={{ display: 'inline-flex', ...(page === 'founding' ? { color: INK } : null) }}>
          <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"><path d={SPARK_PATH} /></svg>
        </a>
        {REPO_PUBLIC && (
          <a className="lnk" href="https://github.com/meetbalance-app/balance" target="_blank" rel="noopener noreferrer" data-umami-event="github"
            aria-label="GitHub" title="GitHub" style={{ display: 'inline-flex' }}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d={GITHUB_PATH} /></svg>
          </a>
        )}
        <LocaleDropdown locale={locale} onPick={onPickLocale} urls={urls} />
      </div>
    </header>
  );
}

/**
 * THE CLOSING BAND, AND THE PAGE'S FOOT IS IN IT — on both pages. Her brief of 23 September 2026
 * (option 2a) made the band one rounded card with the foot under a hairline in it, and the owner
 * put the same whole block on the founding page the same evening, so it lives here once rather
 * than twice. The loose footer that stood under the band is gone, and with it her earlier answer
 * that the foot kept three links.
 *
 * The card: the band as it was — the mark, the headline, the sentence, *Install Balance* — with
 * four corners of 24px, the same corner as the page's large cards, width and place unchanged, and
 * 56px of linen under it to the bottom of the page. On the founding page *Install Balance* goes to
 * the home page's install block, which is where it goes on the home page too.
 *
 * The foot: the licence line on the left; on the right exactly the header's links in the header's
 * order, then the three language codes. No wordmark and no GitHub glyph — the mark is on the band.
 * The links do what the header's do: section links jump (to the home page, from founding), Founding
 * and GitHub leave, and a language code goes to this page in that language and remembers the
 * choice. If the row does not fit on one line the right-hand group wraps under the licence line;
 * nothing is shortened.
 *
 * THE LEGAL LINKS ARE BEHIND THEIR SWITCHES (config.ts), beside the licence line: privacy behind
 * `PRIVACY_ENABLED`, the terms and the imprint behind `CLOUD_LEGAL_ENABLED`, and so are the pages
 * behind them: vite.config.ts builds each only while its switch is on, so no link here points at a
 * page that is not there, and no page is there that this foot does not name (#487).
 */
export function ClosingBand({ locale, copy, page, onPickLocale }: {
  locale: Locale; copy: Copy; page: ChromePage; onPickLocale: (l: Locale) => void;
}) {
  const { cta, nav } = copy;
  const urls = PAGE_URLS[page];
  return (
    <>
      {/* The page's only dark surface. The mark on it is the app's ochre and the headline's italic
          a lighter gold: GOLD itself measures too dark on #2F3B2E. */}
      {/* ALWAYS 24px OF LINEN BESIDE IT (her answer of 23 September 2026): `min(1440px, 100% − 48px)`
          of the WINDOW, centred, so nothing changes from 1488 up and below that the card narrows
          and its corners stay visible. The window is read as the page wrapper's container width
          (`.lp-page`), not `100vw`, which counts a classic scrollbar and would leave 16px. */}
      <div className="cta-card" style={{ background: BAND, color: BG, borderRadius: 24, overflow: 'hidden' }}>
        <div className="cta-band" style={{ padding: '64px 96px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 56 }}>
          <div className="cta-band-words" style={{ display: 'flex', alignItems: 'center', gap: 34 }}>
            <Mark h={39.25} stroke={BAND_MARK} sw={4.5} />
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <h2 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontSize: 44, fontWeight: 400, letterSpacing: '-.02em', lineHeight: 1.05 }}>{cta.head} <em style={{ color: BAND_GOLD }}>{cta.headItalic}</em></h2>
              <p style={{ margin: 0, maxWidth: 560, fontSize: 15.5, lineHeight: 1.55, color: BAND_INK, textWrap: 'pretty' }}>{cta.sub}</p>
            </div>
          </div>
          <a className="btn" href={homeHref(page, locale, '#install')} style={{ flex: '0 0 auto', display: 'inline-flex', alignItems: 'center', gap: 11, height: 54, padding: '0 30px 0 26px', borderRadius: 999, background: BG, color: INK, fontSize: 16.5, fontWeight: 500 }}>
            <Mark h={14.72} stroke={INK} sw={6} />{cta.button}<Arrow />
          </a>
        </div>
        <div className="band-foot" style={{ padding: '0 96px 34px' }}>
          <div style={{ borderTop: '1px solid rgba(243,240,236,.14)', paddingTop: 26, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 24, flexWrap: 'wrap' }}>
            <span style={{ display: 'flex', alignItems: 'center', gap: 20, flexWrap: 'wrap', fontSize: 13, color: BAND_MUTED }}>
              {copy.footerLegal}
              {PRIVACY_ENABLED && (
                <a className="band-lnk band-lnk-muted" href={PRIVACY_URLS[locale]} aria-current={page === 'privacy' ? 'page' : undefined}>{copy.legal.privacy}</a>
              )}
              {CLOUD_LEGAL_ENABLED && (
                <>
                  <a className="band-lnk band-lnk-muted" href={TERMS_URLS[locale]} aria-current={page === 'terms' ? 'page' : undefined}>{copy.legal.terms}</a>
                  <a className="band-lnk band-lnk-muted" href={IMPRESSUM_URLS[locale]} aria-current={page === 'impressum' ? 'page' : undefined}>{copy.legal.impressum}</a>
                </>
              )}
            </span>
            <div className="band-foot-links" style={{ display: 'flex', alignItems: 'center', gap: 26, flexWrap: 'wrap', fontSize: 13.5 }}>
              <a className="band-lnk" href={homeHref(page, locale, '#how')}>{nav.how}</a>
              <a className="band-lnk" href={homeHref(page, locale, '#features')}>{nav.features}</a>
              <a className="band-lnk" href={homeHref(page, locale, '#pricing')}>{nav.pricing}</a>
              <a className="band-lnk" href={FOUNDING_URLS[locale]} aria-current={page === 'founding' ? 'page' : undefined}>{nav.founding}</a>
              {REPO_PUBLIC && (
                <a className="band-lnk" href="https://github.com/meetbalance-app/balance" target="_blank" rel="noopener noreferrer" data-umami-event="github">GitHub</a>
              )}
              {LOCALES.length > 1 && (
                <>
                  <span aria-hidden="true" style={{ width: 1, height: 14, background: 'rgba(243,240,236,.2)' }} />
                  <span style={{ display: 'flex', gap: 12, fontSize: 12.5, letterSpacing: '.04em' }}>
                    {/* The current language is not a link (her answer): it says where you are. */}
                    {LOCALES.map((l) => (locale === l ? (
                      <span key={l} aria-current="page" style={{ color: BG, fontWeight: 600 }}>{LOCALE_LABEL[l]}</span>
                    ) : (
                      <a key={l} className="band-lnk band-lnk-muted" href={urls[l]} hrefLang={l} data-umami-event="language-switch" data-umami-event-lang={l}
                        onClick={() => onPickLocale(l)}>
                        {LOCALE_LABEL[l]}
                      </a>
                    )))}
                  </span>
                </>
              )}
            </div>
          </div>
        </div>
      </div>
      <div aria-hidden="true" style={{ height: 56 }} />
    </>
  );
}

/**
 * The pill — an honesty marker, not decoration.
 *
 * It says in words what the thing under it is. The hero's says the figure below is an example and
 * not the reader's own money; the founding page's two say which part of the page you are in. Her
 * founding revision names it by pointing at the hero's: "dezelfde als `Example month`". So it is
 * the same one, not a second one with the same measurements.
 */
export function Pill({ children }: { children: string }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7, padding: '5px 12px', border: `1px solid ${BORDER_STRONG}`, borderRadius: 999, fontSize: 10.5, fontWeight: 600, letterSpacing: '.11em', textTransform: 'uppercase', color: INK3, background: TINT }}>
      <span style={{ width: 6, height: 6, borderRadius: '50%', background: DOT }} />{children}
    </span>
  );
}
