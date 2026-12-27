import { useEffect, useState, type CSSProperties } from 'react';

import { Lockup } from '../Brand';
import type { Copy, Locale } from '../copy';
import { LEGAL, PLACEHOLDER, type LegalBlock, type LegalDoc } from '../legal';
import {
  BG, BORDER, BORDER_STRONG, CHIP_SCALE_BD, DOT, DRAFT_BG, DRAFT_BORDER, DRAFT_INK, INK, INK2, INK3,
  INK_BODY, SERIF_DISPLAY, SURFACE, TINT,
} from '../theme';
import { HOME_URLS, LEGAL_URLS, type LegalPage } from '../urls';
import { ClosingBand, LocaleDropdown, LocaleSwitcher, rememberLocale } from './Shared';

/**
 * The three legal pages: privacy, terms and the imprint (#487).
 *
 * HER LAYOUT OF 7 SEPTEMBER 2026 (`balance-juridisch`): the landing's 66px bar with only the way
 * back and the language, a head with the page's title and one line under it, a contents rail that
 * stays in view and marks the section the reader is in, and a 760px reading column. Her
 * Privacy/Terms toggle is a row of LINKS here, because each page has its own URL and a section of
 * it has to be linkable (`/privacy/#p4`); the imprint is the third, at the owner's request of
 * 25 September. Her concept band and her ochre review notes stay out, as her delivery says: what is
 * still open is in the placeholders, and those are shown.
 *
 * THE TEXT IS ENGLISH ON EVERY LOCALE until it is translated (legal.ts), so it carries
 * `lang="en"`; the chrome around it — the bar, the page links, the foot — is the reader's own, and
 * a Dutch or German page says in its own language that the text is English.
 *
 * A page is built only while its switch (config.ts) is on: vite.config.ts leaves its three entries
 * out otherwise, and scripts/check_legal_pages.mjs holds dist to that. The row of pages names the
 * ones that are on, which are the ones `LEGAL` carries (legal.ts).
 */

const PAGES = (['privacy', 'terms', 'impressum'] as const).filter((p) => LEGAL[p]);
/** Section ids as her drawing numbers them: `p1`… for privacy, `t1`… for terms, `i1`… here. */
const PREFIX: Record<LegalPage, string> = { privacy: 'p', terms: 't', impressum: 'i' };

const MICRO: CSSProperties = { fontSize: 10.5, fontWeight: 600, letterSpacing: '.1em', textTransform: 'uppercase', color: INK3 };
const BODY: CSSProperties = { margin: 0, fontSize: 15.5, lineHeight: 1.7, color: INK_BODY, textWrap: 'pretty' };
const BOX: CSSProperties = { border: `1px solid ${BORDER}`, borderRadius: 12, background: SURFACE };
/** Her data table's four columns. */
const TABLE_HEAD = ['Data', 'Purpose', 'Basis', 'Kept'];
const TABLE_COLS = '1.15fr 1.5fr 1fr 1fr';

/** Text with its placeholders shown AS placeholders: marked, so an unfilled detail cannot pass for a real one. */
function Rich({ text }: { text: string }) {
  return (
    <>
      {text.split(PLACEHOLDER).map((part, i) => (i % 2 === 1 ? (
        <mark key={i} data-placeholder="" style={{ padding: '0 4px', borderRadius: 4, background: DRAFT_BG, color: DRAFT_INK, boxShadow: `inset 0 0 0 1px ${DRAFT_BORDER}`, fontWeight: 600 }}>
          {part}
        </mark>
      ) : part))}
    </>
  );
}

function Block({ block }: { block: LegalBlock }) {
  switch (block.kind) {
    case 'p':
      return <p style={BODY}><Rich text={block.text} /></p>;
    case 'short':
      return (
        <div style={{ ...BOX, display: 'flex', flexDirection: 'column', gap: 11, padding: '22px 24px' }}>
          {block.items.map((item) => (
            <span key={item} style={{ display: 'flex', gap: 13, alignItems: 'baseline', fontSize: 15, lineHeight: 1.6 }}>
              <span style={{ width: 5, height: 5, borderRadius: '50%', background: DOT, flex: 'none', transform: 'translateY(-4px)' }} />
              <span><Rich text={item} /></span>
            </span>
          ))}
        </div>
      );
    case 'cards':
      return (
        <div className="legal-cards" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 20 }}>
          {block.items.map(([label, body]) => (
            <div key={label} style={{ ...BOX, display: 'flex', flexDirection: 'column', gap: 8, padding: '20px 22px' }}>
              <span style={{ ...MICRO, fontSize: 11, letterSpacing: '.13em' }}>{label}</span>
              <p style={{ ...BODY, fontSize: 14.5, lineHeight: 1.65 }}><Rich text={body} /></p>
            </div>
          ))}
        </div>
      );
    case 'table':
      return (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <span style={MICRO}>{block.caption}</span>
          <div style={{ ...BOX, overflow: 'hidden' }}>
            <div className="legal-thead" style={{ ...MICRO, display: 'grid', gridTemplateColumns: TABLE_COLS, padding: '12px 20px', borderBottom: `1px solid ${BORDER}` }}>
              {TABLE_HEAD.map((head) => <span key={head}>{head}</span>)}
            </div>
            {block.rows.map((row, r) => (
              <div key={row[0]} className="legal-row" style={{ display: 'grid', gridTemplateColumns: TABLE_COLS, padding: '14px 20px', borderTop: r > 0 ? `1px solid ${CHIP_SCALE_BD}` : undefined, fontSize: 13.5, lineHeight: 1.55, color: INK_BODY }}>
                {row.map((cell, c) => (
                  <span key={TABLE_HEAD[c]} data-label={c > 0 ? TABLE_HEAD[c] : undefined}
                    style={{ paddingRight: c < 3 ? 14 : 0, fontWeight: c === 0 ? 600 : undefined, color: c > 1 ? INK2 : undefined }}>
                    <Rich text={cell} />
                  </span>
                ))}
              </div>
            ))}
          </div>
        </div>
      );
    case 'list':
      return (
        <div style={{ display: 'flex', flexDirection: 'column', borderBottom: `1px solid ${CHIP_SCALE_BD}` }}>
          {block.items.map(([name, what]) => (
            <div key={name} className="legal-party" style={{ display: 'grid', gridTemplateColumns: '200px minmax(0, 1fr)', gap: 24, padding: '14px 0', borderTop: `1px solid ${CHIP_SCALE_BD}`, fontSize: 14.5, lineHeight: 1.6 }}>
              <span style={{ fontWeight: 600 }}><Rich text={name} /></span>
              <span style={{ color: INK2 }}><Rich text={what} /></span>
            </div>
          ))}
        </div>
      );
  }
}

export function Legal({ page, doc, locale, copy }: { page: LegalPage; doc: LegalDoc; locale: Locale; copy: Copy }) {
  const ids = doc.sections.map((_, i) => `${PREFIX[page]}${i + 1}`);
  const [here, setHere] = useState(ids[0]);
  const english = locale === 'en' ? undefined : 'en';
  const updated = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
    .format(new Date(`${doc.updated}T00:00:00Z`));

  /* THE RAIL MARKS WHERE THE READER IS, as her delivery asks: the first section with any part in the
     top 45% of the window. An observer rather than a scroll listener, so nothing runs per frame. */
  useEffect(() => {
    const inView = new Map<string, boolean>();
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) inView.set(e.target.id, e.isIntersecting);
      const first = ids.find((id) => inView.get(id));
      if (first) setHere(first);
    }, { rootMargin: '0px 0px -55% 0px' });
    for (const id of ids) {
      const el = document.getElementById(id);
      if (el) io.observe(el);
    }
    return () => io.disconnect();
  }, [page]);

  return (
    <div className="lp-page" style={{ background: BG, color: INK }}>
      <div className="lp" data-legal-page={page} style={{ width: '100%', maxWidth: 1440, margin: '0 auto', fontFamily: "'Hanken Grotesk', sans-serif" }}>

        {/* Her bar: the lockup home, the way back, and the language; nothing else. */}
        <header style={{ height: 66, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 20, padding: '0 96px', borderBottom: `1px solid ${BORDER}` }}>
          <a href={HOME_URLS[locale]} style={{ display: 'flex' }}><Lockup size={23} /></a>
          <div style={{ display: 'flex', alignItems: 'center', gap: 26, fontSize: 15 }}>
            <a className="lnk" href={HOME_URLS[locale]}>← {copy.legal.back}</a>
            <span className="nav-links" style={{ display: 'flex', alignItems: 'center', gap: 26 }}>
              <span style={{ width: 1, height: 20, background: BORDER_STRONG }} />
              <LocaleSwitcher locale={locale} onPick={rememberLocale} urls={LEGAL_URLS[page]} />
            </span>
            <span className="nav-compact"><LocaleDropdown locale={locale} onPick={rememberLocale} urls={LEGAL_URLS[page]} /></span>
          </div>
        </header>

        <div className="legal-head" style={{ padding: '72px 96px 0', display: 'flex', flexDirection: 'column', gap: 26 }}>
          <div lang={english} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <span style={{ ...MICRO, letterSpacing: '.13em' }}>Legal</span>
            <h1 className="legal-h1" style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontSize: 56, fontWeight: 400, letterSpacing: '-.022em', lineHeight: 1.04 }}>{doc.title}</h1>
            <p style={{ margin: 0, maxWidth: 680, fontSize: 16.5, lineHeight: 1.6, color: INK2, textWrap: 'pretty' }}>{doc.intro}</p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
            <nav style={{ display: 'inline-flex', padding: 3, border: `1px solid ${BORDER_STRONG}`, borderRadius: 999, background: TINT }}>
              {PAGES.map((p) => (
                <a key={p} className={p === page ? undefined : 'lnk'} href={LEGAL_URLS[p][locale]} aria-current={p === page ? 'page' : undefined}
                  style={{ display: 'inline-flex', alignItems: 'center', height: 34, padding: '0 18px', borderRadius: 999, fontSize: 13.5, fontWeight: 500, ...(p === page ? { background: INK, color: SURFACE } : null) }}>
                  {copy.legal[p]}
                </a>
              ))}
            </nav>
            <span lang={english} style={{ fontSize: 12.5, color: INK3 }}>Last updated {updated}</span>
          </div>
          {copy.legal.englishOnly && <p style={{ margin: 0, fontSize: 14, lineHeight: 1.6, color: INK2 }}>{copy.legal.englishOnly}</p>}
        </div>

        <div className="legal-grid" lang={english} style={{ padding: '52px 96px 96px', display: 'grid', gridTemplateColumns: '280px minmax(0, 1fr)', gap: 64, alignItems: 'start' }}>
          <nav className="legal-toc" aria-label="On this page" style={{ position: 'sticky', top: 24, display: 'flex', flexDirection: 'column', gap: 12, paddingTop: 6 }}>
            <span style={{ ...MICRO, letterSpacing: '.12em' }}>On this page</span>
            {doc.sections.map((s, i) => (
              <a key={ids[i]} href={`#${ids[i]}`} aria-current={here === ids[i] ? 'location' : undefined}
                style={{ display: 'flex', gap: 12, fontSize: 13.5, lineHeight: 1.45, color: here === ids[i] ? INK : INK_BODY, fontWeight: here === ids[i] ? 600 : 400 }}>
                <span style={{ width: 16, flex: 'none', color: INK3 }}>{i + 1}</span>{s.title}
              </a>
            ))}
          </nav>
          <article style={{ maxWidth: 760, display: 'flex', flexDirection: 'column', gap: 40 }}>
            {doc.sections.map((s, i) => (
              <section key={ids[i]} id={ids[i]} className="legal-sec" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                <h2 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontSize: 28, fontWeight: 500, letterSpacing: '-.014em', lineHeight: 1.2 }}>{i + 1} · {s.title}</h2>
                {s.blocks.map((block, j) => <Block key={j} block={block} />)}
              </section>
            ))}
          </article>
        </div>

        <ClosingBand locale={locale} copy={copy} page={page} onPickLocale={rememberLocale} />
      </div>
    </div>
  );
}
