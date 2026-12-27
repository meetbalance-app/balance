import type { Copy, FoundingCopy, Locale } from '../copy';
import { Arrow, Mark } from '../Brand';
import { ClosingBand, Header, Pill, rememberLocale } from './Shared';
import { DEMO_LINKED } from '../config';
import { DEMO_URLS, HOME_URLS } from '../urls';
import {
  BAND, BORDER, BORDER_STRONG, GOLD, INK, INK2, INK_BODY, BG, SERIF_DISPLAY, SURFACE,
} from '../theme';

/**
 * The founding page — her revision of 8 September 2026 (`balance-landing-founding`).
 *
 * WHAT CHANGED IS THE PLACEMENT, NOT THE WORDS. Every sentence on this page was already here; her
 * delivery says so in as many words ("de tekst blijft letterlijk zoals hij nu is") and the five
 * things it forbids are all about form. So this file moves copy around and sets type; it writes
 * none. The one edit to `copy.ts` splits the headline into `head` + `headItalic`, which is the
 * split every other display heading on the landing already uses — the same sentence, marked up.
 *
 * IT IS NOW A NORMAL PAGE OF THE LANDING, which is the whole point of the revision. It had grown
 * its own 820px reading column, its own header with a `← Home` link, and its own centred footer,
 * so the page that asks for money was the one page that did not look like the site. It now sits on
 * the landing's 1440 grid with 96px margins and renders the shared `Header` and `ClosingBand`.
 *
 * FOUR SECTIONS, AND THE MIDDLE COLUMN OF THE FIRST TWO IS EMPTY ON PURPOSE. Her grids are
 * `minmax(0,640px) 1px minmax(0,1fr)` and `1.35fr 1px 1fr` — a 1px column carrying nothing. It
 * looks like a mistake until you reach section 3, where the same 1px column is the one vertical
 * rule on the page. Keeping the shape identical in all three means the difference between "there
 * is a line here" and "there is not" is a background and nothing else.
 *
 * WHAT IS DELIBERATELY ABSENT: no green (the closing band is the home page's, one green field per
 * page), no animation (the loop belongs to the hero), no bordered cards for the two contributions,
 * and no disabled button in the checkout row. Her drawing has exactly six rules on it — measured,
 * not counted from the prose: under the header, three section separations, the vertical between
 * the two contributions, and the one above the small print. The checkout row's top border and the
 * footer's hairline are the two she names separately. There is no rule between the questions and
 * the footer, which is why the footer is asked here for `rule={false}`.
 *
 * THE OWNER'S DECISIONS OF 24 SEPTEMBER 2026 (#1282) CHANGE THE WORDS, which her revision did not.
 * A section on who Balance is for sits between the letter and the honesty pieces, so the reader the
 * letter tells "if it's not for you, that's fine" can find out before being asked for anything.
 * The section and rule counts above describe her drawing of 8 September, not this page.
 *
 * NO AMOUNTS AND NO SPONSORSHIP SINCE #2604 (the owner's choice A, 27 October 2026). The founding
 * checkout went, and with it the one-time amounts, the thank-you and the closed checkout row: a page
 * that names a figure nobody can pay is a promise it cannot keep. Section 4 now offers what a reader
 * can do today, the install and, while `DEMO_LINKED` is on, the live demo, each a link that works now; a founders scheme on
 * Stripe is for later and is not built here.
 */

const SECTION = { display: 'grid', alignItems: 'start' } as const;

/** Her section heading in the two honesty pieces: 32px, and the body under it at 15.5/1.75. */
function Piece({ head, body }: { head: string; body: string }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <h2 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: 32, lineHeight: 1.15, letterSpacing: '-.018em', color: INK, textWrap: 'balance' }}>{head}</h2>
      <p style={{ margin: 0, fontSize: 15.5, lineHeight: 1.75, color: INK_BODY }}>{body}</p>
    </div>
  );
}

export function Founding({ locale, copy }: { locale: Locale; copy: Copy }) {
  const t = (copy.founding ?? {}) as FoundingCopy;

  return (
    <div className="lp-page" style={{ background: BG, color: INK }}>
      <div className="lp" style={{ width: '100%', maxWidth: 1440, margin: '0 auto', fontFamily: "'Hanken Grotesk', sans-serif" }}>

        <Header locale={locale} nav={copy.nav} page="founding" onPickLocale={rememberLocale} />

        {/* 1 · THE HEAD AND THE LETTER.
            Her drawing puts the first paragraph of the letter beside the headline and level with
            its top, not under it — the reader meets the person and the offer in one glance, which
            is why the kicker, the head and the subtitle are a 640px column rather than the page. */}
        <section className="fnd fnd-first" style={{ ...SECTION, gridTemplateColumns: 'minmax(0,640px) 1px minmax(0,1fr)', padding: '84px 96px 88px' }}>
          {/* The column STRETCHES; only the pill shrinks. `align-items: flex-start` here would
              shrink-wrap the heading and the subtitle too, and a subtitle sized to its own longest
              word wraps where the words happen to fall rather than where the column ends — the
              head and subtitle both fill the 582px the column leaves. The pill gets its own block
              instead, inside which an inline-flex span is as wide as its label.
              THE RIGHT MARGIN IS 58, NOT HER 72 (the owner, 2 October 2026, #1858), so the Dutch
              subline takes the two lines her rule allows at 1440 and 1024 rather than three. Ten
              pixels narrower is enough only where Chromium rounds each glyph to a whole pixel (Linux,
              hinted); with fractional glyph widths, the way macOS sets text, the Dutch needs 59.5 or
              less, and 58 leaves it 1.8px. German keeps its short form on three lines; English two. */}
          <div className="fnd-gut fnd-head" style={{ display: 'flex', flexDirection: 'column', gap: 24, paddingRight: 58 }}>
            <div><Pill>{copy.nav.founding}</Pill></div>
            {/* 62px is her measurement at 1440 and `clamp` reaches it exactly there. It is not a
                concession to the phone — she says outright that 390px gets its own source and that
                this page must not be measured against it — but a fixed 62px on a narrow screen
                breaks the one thing she does rule on, which is that the words stay as they are. */}
            <h1 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: 'clamp(38px, 4.31vw, 62px)', lineHeight: 1.04, letterSpacing: '-.022em', color: INK, textWrap: 'balance' }}>
              {t.hero?.head}<br /><em style={{ color: GOLD }}>{t.hero?.headItalic}</em>
            </h1>
            <p style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontStyle: 'italic', fontWeight: 400, fontSize: 19, lineHeight: 1.5, color: INK2 }}>{t.hero?.sub}</p>
          </div>
          <div className="fnd-rule" aria-hidden="true" />
          {/* Under the head below 1185px, where beside it the letter would have under 280px (styles.css). */}
          <div className="fnd-gut fnd-letter" style={{ display: 'flex', flexDirection: 'column', gap: 18, paddingLeft: 72 }}>
            {(t.hero?.intro ?? '').split('\n\n').map((para) => (
              <p key={para} style={{ margin: 0, fontSize: 16.5, lineHeight: 1.7, color: INK_BODY }}>{para}</p>
            ))}
          </div>
        </section>

        {/* 2 · WHO BALANCE IS FOR (owner, 24 September 2026): four readers, each resting on
            something the app does today, so the section promises nothing the product does not do.
            Two across rather than four: at the narrowest width that still has columns, four would
            leave each reader a sliver. */}
        <section style={{ padding: '84px 96px 92px', borderTop: `1px solid ${BORDER}` }}>
          <h2 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: 44, lineHeight: 1.05, letterSpacing: '-.02em', color: INK }}>{t.forWhom?.head}</h2>
          <div className="fnd" style={{ marginTop: 44, display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0,1fr))', gap: '40px 72px' }}>
            {t.forWhom?.items.map((it) => (
              <div key={it.who}>
                <h3 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 500, fontSize: 22, lineHeight: 1.2, letterSpacing: '-.01em', color: INK, textWrap: 'balance' }}>{it.who}</h3>
                <p style={{ margin: '13px 0 0', fontSize: 14.5, lineHeight: 1.7, color: INK2 }}>{it.what}</p>
              </div>
            ))}
          </div>
        </section>

        {/* 3 · THE TWO HONESTY PIECES, side by side rather than stacked. They answer the same
            question from two directions — what we can reach, and what is not switched on yet — so
            reading one without the other is how the page overpromises. */}
        <section className="fnd" style={{ ...SECTION, gridTemplateColumns: '1.35fr 1px 1fr', padding: '80px 96px 84px', borderTop: `1px solid ${BORDER}` }}>
          <div className="fnd-gut" style={{ paddingRight: 64 }}><Piece head={t.privacy?.head ?? ''} body={t.privacy?.body ?? ''} /></div>
          <div className="fnd-rule" aria-hidden="true" />
          <div className="fnd-gut" style={{ paddingLeft: 64 }}><Piece head={t.bankSync?.head ?? ''} body={t.bankSync?.body ?? ''} /></div>
        </section>

        {/* 4 · WHAT YOU CAN DO TODAY (#2604). Her centred pill and sentence over the honesty
            pieces' two columns and their one vertical rule, so the section reads as part of the
            page rather than a card dropped on it. Each column ends in a real door — the live demo,
            the install on the home page — and the button pair is the hero's: dark for the demo,
            outlined for the install. */}
        <section style={{ padding: '88px 96px 92px', borderTop: `1px solid ${BORDER}` }}>
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 20 }}>
            <Pill>{t.today?.head ?? ''}</Pill>
            <p style={{ margin: 0, maxWidth: 720, textAlign: 'center', fontSize: 17, lineHeight: 1.6, color: INK2, textWrap: 'balance' }}>{t.today?.intro}</p>
          </div>
          <div className="fnd fnd-today" style={{ ...SECTION, marginTop: 56, ...(DEMO_LINKED ? { gridTemplateColumns: '1fr 1px 1fr' } : { gridTemplateColumns: 'minmax(0, 560px)', justifyContent: 'center' }) }}>
            {DEMO_LINKED && (<>
            <div className="fnd-gut" style={{ paddingRight: 64, display: 'flex', flexDirection: 'column', gap: 16, alignItems: 'flex-start' }}>
              <Piece head={t.today?.demo.head ?? ''} body={t.today?.demo.body ?? ''} />
              <a className="btn" href={DEMO_URLS[locale]} target="_blank" rel="noopener noreferrer" data-umami-event="demo"
                style={{ marginTop: 8, display: 'inline-flex', alignItems: 'center', gap: 11, height: 50, padding: '0 26px 0 22px', borderRadius: 999, background: BAND, color: SURFACE, fontSize: 15.5, fontWeight: 500 }}>
                <Mark h={13.08} stroke={SURFACE} sw={6} />{t.today?.demo.link}<Arrow />
              </a>
            </div>
            <div className="fnd-rule" aria-hidden="true" style={{ alignSelf: 'stretch', background: BORDER }} />
            </>)}
            <div className="fnd-gut" style={{ paddingLeft: DEMO_LINKED ? 64 : 0, display: 'flex', flexDirection: 'column', gap: 16, alignItems: 'flex-start' }}>
              <Piece head={t.today?.install.head ?? ''} body={t.today?.install.body ?? ''} />
              <a className="btn" href={`${HOME_URLS[locale]}#install`}
                style={{ marginTop: 8, display: 'inline-flex', alignItems: 'center', height: 50, padding: '0 26px', borderRadius: 999, border: `1px solid ${BORDER_STRONG}`, color: INK, fontSize: 15.5, fontWeight: 500 }}>
                {t.today?.install.link}
              </a>
            </div>
          </div>
        </section>

        {/* 5 · THE QUESTIONS, side by side. Under each other they read as a FAQ nobody finishes;
            across, both are answered in one look, which is the only way the second one — is my
            budget really private — gets read at all. Two since 24 September 2026: the pre-order
            question went with the page's other ways of saying that nothing is bought here. */}
        <section style={{ padding: '84px 96px 92px', borderTop: `1px solid ${BORDER}` }}>
          <h2 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: 44, lineHeight: 1.05, letterSpacing: '-.02em', color: INK }}>{t.faq?.head}</h2>
          <div className="fnd" style={{ marginTop: 44, display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0,1fr))', gap: 44 }}>
            {t.faq?.items.map((it) => (
              <div key={it.q}>
                <h3 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 500, fontSize: 22, lineHeight: 1.2, letterSpacing: '-.01em', color: INK, textWrap: 'balance' }}>{it.q}</h3>
                <p style={{ margin: '13px 0 0', fontSize: 14.5, lineHeight: 1.7, color: INK2 }}>{it.a}</p>
              </div>
            ))}
          </div>
        </section>

        {/* The home page's closing band, foot and all — the owner, 23 September 2026. */}
        <ClosingBand locale={locale} copy={copy} page="founding" onPickLocale={rememberLocale} />

      </div>
    </div>
  );
}
