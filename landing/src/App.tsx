import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react';
import { EASE, onScrollInto, revealFrom } from './reveal';
import { COPY, type CardsCopy, type Copy, type Locale } from './copy';
import {
  INK, INK2, INK3, MUTED, BG, SURFACE, TINT, SAGE, GREEN, TEAL, CLAY, OCHRE, MAUVE, BORDER, BORDER_STRONG, SOFT, HAIR, SERIF_DISPLAY, GOLD, CARD, BAND, CHIP_SCALE_BD, INK_BODY, BAND_INK, BAND_GOLD,
} from './theme';
import { HeroSign, SIGN_HEIGHT } from './components/HeroSign';
import { Untangle } from './components/Untangle';
import { ClosingBand, Header, Pill, rememberLocale } from './components/Shared';
import { WaitlistForm } from './components/WaitlistForm';
import { DEMO_LINKED, WAITLIST_ENABLED } from './config';
import { Lockup, Mark, Arrow } from './Brand';
import { DEMO_URLS, FOUNDING_URLS } from './urls';
import {
  CURRENCIES, amountIn, boardImage, cloudPrices, currencyForPage, paymentRoute, symbolOf, type Currency,
} from './prices';



function Avatar({ ch, tint, fg }: { ch: string; tint: string; fg: string }) {
  return <div style={{ width: 34, height: 34, borderRadius: '50%', background: tint, color: fg, display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 600, fontSize: 14, flexShrink: 0 }}>{ch}</div>;
}
function copyText(text: string) {
  if (navigator.clipboard?.writeText) { navigator.clipboard.writeText(text).catch(() => fallbackCopy(text)); return; }
  fallbackCopy(text);
}
function fallbackCopy(text: string) {
  const ta = document.createElement('textarea');
  ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.appendChild(ta); ta.focus(); ta.select();
  try { document.execCommand('copy'); } catch { /* ignore */ }
  document.body.removeChild(ta);
}
/** `boxed` is the pricing delivery's variant: a bordered 28x28 square rather than a bare glyph,
 *  because there it sits on the page's own ground instead of on a dark terminal plate. */
function CopyButton({ text, label, boxed }: { text: string; label: string; boxed?: boolean }) {
  const [done, setDone] = useState(false);
  const box: CSSProperties = boxed
    ? { flex: '0 0 auto', display: 'grid', placeItems: 'center', width: 28, height: 28, padding: 0, border: `1px solid ${BORDER}`, borderRadius: 8, background: TINT, color: INK3 }
    : { background: 'none', border: 'none', padding: 0, display: 'inline-flex', alignItems: 'center', color: MUTED };
  const size = boxed ? 14 : 18;
  return (
    <button className="copybtn" type="button" aria-label={label} onClick={() => { copyText(text); setDone(true); setTimeout(() => setDone(false), 1600); }}
      style={{ cursor: 'pointer', ...box }}>
      {done
        ? <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={SAGE} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round"><path d="M20 6L9 17l-5-5" /></svg>
        : <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6}><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V5a2 2 0 0 1 2-2h10" /></svg>}
    </button>
  );
}

/* ─── Date helpers — keep the demo cards fresh ────────────────────────────── */
/* Dates in the mockups follow the page's language. They used to be English arrays, so the Dutch
   and German pages read "September 2026", "Mon" and "Sunday 9 Aug" (#818 follow-up). The English
   page is American, its dates too (the designer, 5 October 2026, #2129): a day and a month go through
   the en-US formatter whole, "Oct 9", "Saturday, Sep 5", never an abbreviation of our own; Dutch and
   German put the day first as they did, "9 okt". */
const INTL: Record<Locale, string> = { en: 'en-US', nl: 'nl-NL', de: 'de-DE' };
const fmt = (locale: Locale, d: Date, opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(INTL[locale], opts).format(d).replace(/\.$/, '');
const monthShort = (locale: Locale, d: Date) => fmt(locale, d, { month: 'short' });
/* A day and its month in the language's own order and marks, as the app's `formatDate` writes
   them: written by hand as day, space, month, German read "9 Okt" for "9. Okt." (#2118). */
const dayMonth = (locale: Locale, d: Date, weekday?: 'long') => new Intl.DateTimeFormat(INTL[locale], { weekday, day: 'numeric', month: 'short' }).format(d);
/* THOUSANDS AND DECIMALS BELONG TO THE READER. Both of these said `en-US` or `toFixed`, so a
   Dutch page printed €1,240 — which a Dutch reader parses as one euro twenty-four — and €34.20
   where the separator is a comma. `INTL` is the same map every date on this page already goes
   through; money goes through it too, and every hand-written amount in the illustration cards
   below was converted with it on 11 September 2026 rather than left as a string.
   THE SIGN IS THE PAGE'S CURRENCY (#1857), and the switch at the prices does not reach it (the
   owner, 1 October 2026, #1877): it changes the prices only, so the story cards stay in dollars on
   the English page whatever it shows. Dutch and German are always in euros.
   THE SIDE OF THE SIGN BELONGS TO THE READER TOO (#2074): German writes the sign after the figure,
   "64,21 €", as the German prices in copy.ts and the app's `formatEur` do, with a no-break space so
   the two never part; Dutch and English keep it in front, against the figure ("€34,20", "$80.57").
   Intl says which side, the way the app's `currencyAffix` asks it; the sign stays `symbolOf`,
   because Intl's own currency style would put a space into the Dutch "€ 34,20". */
type AmountStyle = { locale: Locale; currency: Currency };
const figure = (locale: Locale, n: number, decimals: number) =>
  n.toLocaleString(INTL[locale], { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
const withSign = ({ locale, currency }: AmountStyle, text: string) =>
  new Intl.NumberFormat(INTL[locale], { style: 'currency', currency, currencyDisplay: 'narrowSymbol' })
    .formatToParts(0).findIndex((part) => part.type === 'currency') === 0
    ? `${symbolOf(currency)}${text}`
    : `${text}\u00a0${symbolOf(currency)}`;
const money0 = (p: AmountStyle, n: number) => withSign(p, figure(p.locale, Math.round(n), 0));
const money2 = (p: AmountStyle, n: number) => withSign(p, figure(p.locale, n, 2));
const now = () => new Date();
const curMonthShort = (locale: Locale) => monthShort(locale, now());
const curMonthLong = (locale: Locale) => fmt(locale, now(), { month: 'long', year: 'numeric' });
/* Every word a mockup shows comes from copy.ts (`cards`), so a Dutch page reads Dutch; `fill`
   puts the figures into the holes. */
type CardProps = { c: CardsCopy } & AmountStyle;
/* THE EXAMPLES FOLLOW THE PAGE, as its currency does (the owner, 1 October 2026, #1877). The English
   page is American: the designer's shops and account labels of that day (Trader Joe's, Amazon,
   Xfinity, Target, Shell, Chipotle; Checking ····4821 and Savings ····7310 where a Dutch card prints
   an IBAN), and amounts the American demo household really books, in dollars and never converted
   (`backend/app/services/demo_household_us.py`, seeded on 1 October 2026: its September and its
   year to date). Each card picks its rows with this; the names that are words (Salary, Gym) still
   come from copy.ts.
   THE GERMAN PAGE IS GERMAN IN THE SAME WAY (the owner, 1 October 2026, evening, #1903): where the
   Dutch cards name Albert Heijn, bol.com, Ziggo, Q-Park and HelloFresh, the German ones name REWE,
   Otto, Telekom, Aral and Vapiano, and Amazon.com becomes Amazon.de. Their amounts are what the
   Dutch demo household books, in euros (`GERMAN_SEPTEMBER` below): a European household's own
   month, under German names. */
const american = (locale: Locale) => currencyForPage(locale) === 'USD';
const german = (locale: Locale) => locale === 'de';
/* A ROW'S LETTER IS ITS NAME'S. A shop row takes its initial from the name; the rows whose name is a
   word wrote theirs by hand, in English (S for Salary, C for Checking, G for Gym), so the German page
   showed S beside Gehalt and C beside Girokonto. There the letter is the label's own (#1903). The
   Dutch rows keep the letters they had: #1903 leaves the Dutch page as it is. */
const letter = (locale: Locale, label: string, english: string) => (german(locale) ? label[0] : english);
/* THE GERMAN CARDS' AMOUNTS ARE THE DUTCH HOUSEHOLD'S SEPTEMBER (#1903), as the English cards' are
   the American household's: what `backend/app/services/demo_data.py` books in September 2026, seeded
   on 1 October 2026, in euros and never converted. Telekom is its Ziggo of the 4th, the transfer
   its savings deposit of the 27th; Spotify, Adobe, the gym and Netflix are its own (REWE, Otto,
   Amazon.de and the salary left with the transactions card, 11 October 2026).
   `backend/tests/test_landing_german_cards.py` holds each figure to that booking. The Dutch page
   keeps the figures it had: #1903 leaves it as it is. */
const GERMAN_SEPTEMBER = {
  spotify: 11.99, savings: 296.57, internet: 54.92, adobe: 65.4, gym: 32.5, netflix: 17.99,
} as const;
const fill = (s: string, vars: Record<string, string | number>) => s.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? ''));
/** Next strictly-future occurrence of day-of-month `dom`, clamped to the month's length. */
function nextDue(dom: number) {
  const d = now();
  const today = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  for (let i = 0; i < 3; i++) {
    const m = new Date(today.getFullYear(), today.getMonth() + i, 1);
    const lastDay = new Date(m.getFullYear(), m.getMonth() + 1, 0).getDate();
    const due = new Date(m.getFullYear(), m.getMonth(), Math.min(dom, lastDay));
    if (due > today) return due;
  }
  return today; // unreachable: three months always contain a future occurrence
}

/* ─── Mockup cards (exact to the new design) ──────────────────────────────── */
/* The two legs of one own-account transfer, tied together. The point of the card is the
   footer: a transfer moves money without spending any, so both totals it could have
   disturbed are shown standing still. */
function TransferCard(p: CardProps) {
  const { c, locale } = p;
  /* An American bank prints no IBAN: under the account's name stand the last four digits, the way
     her card writes them (Checking ····4821, Savings ····7310), and the household's own savings
     deposit of 27 September. A German card shows German IBANs, and only documented examples, never
     a real account: the SWIFT IBAN Registry's example for Germany and the German Wikipedia's (#1903),
     as the Dutch card shows the Dutch registry's.
     A GERMAN IBAN IS 27 CHARACTERS against the Dutch 22, so below about 414px it takes two lines
     (it needs 171px where a 390px phone leaves 164). Broken greedily it left its last two digits
     alone on the second line, which reads as a second number; balanced, it breaks in its middle.
     Its size is the designer's and stays. */
  const x = american(locale)
    ? { from: '····4821', to: '····7310', amount: 321.59 }
    : german(locale)
      ? { from: 'DE89 3704 0044 0532 0130 00', to: 'DE68 2105 0170 0012 3456 78', amount: GERMAN_SEPTEMBER.savings }
      : { from: 'NL91 ABNA 0417 1643 00', to: 'NL20 INGB 0001 2345 67', amount: 500 };
  const legs = [
    { ch: letter(locale, c.currentAccount, 'C'), tint: SOFT, fg: SAGE, name: c.currentAccount, number: x.from, amt: `−${money2(p, x.amount)}`, col: INK },
    { ch: letter(locale, c.savings, 'S'), tint: '#ebf1ee', fg: TEAL, name: c.savings, number: x.to, amt: `+${money2(p, x.amount)}`, col: GREEN },
  ];
  return (
    <div style={{ ...CARD, padding: '28px 30px' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 18 }}>
        <span style={{ fontWeight: 600, fontSize: 16 }}>{c.internalTransfer}</span>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13, fontWeight: 600, color: OCHRE, background: '#f3ede4', padding: '5px 11px', borderRadius: 999 }}>{c.matchedPair}</span>
      </div>
      {/* The tie between the two legs, drawn behind the avatars: 17px is the centre of a
          34px avatar, so the line meets both discs whatever the rows above it do. */}
      <div style={{ position: 'relative' }}>
        <div style={{ position: 'absolute', left: 16, top: 44, bottom: 44, width: 2, background: BORDER, borderRadius: 2 }} />
        {legs.map((l, i) => (
          <div key={i} style={{ position: 'relative', display: 'flex', alignItems: 'center', gap: 13, padding: '14px 0' }}>
            <Avatar ch={l.ch} tint={l.tint} fg={l.fg} />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontWeight: 500, fontSize: 15 }}>{l.name}</div>
              <div style={{ fontSize: 12.5, color: MUTED, fontVariantNumeric: 'tabular-nums', textWrap: german(locale) ? 'balance' : undefined }}>{l.number}</div>
            </div>
            <div style={{ fontWeight: 500, fontSize: 15, color: l.col }}>{l.amt}</div>
          </div>
        ))}
      </div>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', background: '#ebefea', borderRadius: 12, padding: '16px 18px', marginTop: 20 }}>
        <div><div style={{ fontSize: 12, color: MUTED, letterSpacing: '.04em' }}>{c.countedAsSpending}</div><div style={{ fontWeight: 700, fontSize: 18, marginTop: 2 }}>{money2(p, 0)}</div></div>
        <div style={{ textAlign: 'right' }}><div style={{ fontSize: 12, color: MUTED, letterSpacing: '.04em' }}>{c.netWorth}</div><div style={{ fontWeight: 700, fontSize: 18, marginTop: 2 }}>{c.unchanged}</div></div>
      </div>
    </div>
  );
}

/* The envelope card's figures. The American household's own targets: the rent every month,
   groceries topped up to $700, the holiday flights' $1,500; and what its September left to assign,
   its pay less its budgets. Each row, in the card's order (housing, groceries, holiday, dining out),
   has what is available and what was spent (#2076): what was in the envelope is their sum.
   Exported for scripts/check_landing_render.mjs, which draws each bar from it as the board does.
   @public */
export const ENVELOPES = {
  us: { toAssign: 736, housing: 1850, groceriesTo: 700, holidayBy: 1500, available: [0, 434, 675, -16], spent: [1850, 266, 0, 136] },
  eu: { toAssign: 1240, housing: 1420, groceriesTo: 500, holidayBy: 1200, available: [0, 312, 540, -16], spent: [1420, 188, 0, 136] },
} as const;

/** THE ENVELOPE BOARD, and it is deliberately not the pacing card next to it. `BudgetCard` draws
 *  bars of spent-against-budget, which is a category question; this one draws what an envelope
 *  system answers instead — what is left to ASSIGN, and what each envelope has AVAILABLE once last
 *  month's remainder rolled in. The four rows carry states a reader meets on the real board: an
 *  envelope spent to nothing, one still being spent from, one only saved into, and one in the red. */
function EnvelopeCard(p: CardProps) {
  const { c, locale } = p;
  /* THE TARGET IN THE BOARD'S OWN WORDS (#2076): each row writes its target as the board's target
     column does (`budgets.target.*`, word for word), and a row without one shows the board's dash.
     Three of the eight kinds are shown -- every month, up to an amount, an amount by a date --
     because one of each is what proves the amount means nothing without its kind; the fourth row
     has no target on purpose, since a card where every row is perfect teaches nothing. The bar is
     the board's too: what was spent of what was in the envelope, none when it held nothing, and
     full in the expense colour when the envelope is over. */
  const x = american(locale) ? ENVELOPES.us : ENVELOPES.eu;
  const december = fmt(locale, new Date(now().getFullYear(), 11, 1), { month: 'short', year: 'numeric' });
  const targets = [
    fill(c.targetMonthly, { amount: money0(p, x.housing) }),
    fill(c.targetRefill, { amount: money0(p, x.groceriesTo) }),
    fill(c.targetByDate, { amount: money0(p, x.holidayBy), date: december }),
    '—',
  ];
  const rows = [c.housing, c.groceries, c.holiday, c.diningOut].map((name, i) => {
    const available = x.available[i], spent = x.spent[i];
    const held = available + spent, red = available < -0.005;
    return {
      name, target: targets[i], red,
      amt: red ? `−${money0(p, -available)}` : money0(p, available),
      pct: held > 0.005 ? Math.max(0, Math.min(100, (spent / held) * 100)) : 0,
    };
  });
  return (
    <div style={{ ...CARD, padding: '28px 30px' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <span style={{ fontWeight: 600, fontSize: 16 }}>{c.envelopeBoard}</span>
        <span style={{ fontSize: 14, color: MUTED }}>{curMonthLong(locale)}</span>
      </div>
      {/* THE POT, AND THE ONE PRESS THAT EMPTIES IT. Leading with a figure still to distribute is
          the state the screen is interesting in; a zero is where it ENDS. The pill beside it is
          the claim the comparison rests on -- one press covers the red, funds every target and
          counts what is still due -- so it belongs in the picture rather than only in the prose. */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 14, background: TINT, borderRadius: 10, padding: '16px 18px', margin: '22px 0 22px' }}>
        <span style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <span style={{ fontSize: 13, color: INK2 }}>{c.toAssign}</span>
          <span style={{ font: `600 28px 'Hanken Grotesk'`, color: INK, letterSpacing: '-.02em', lineHeight: 1 }}>{money0(p, x.toAssign)}</span>
        </span>
        <span style={{ flex: '0 0 auto', fontSize: 12.5, fontWeight: 600, color: SAGE, background: SOFT, border: `1px solid ${CHIP_SCALE_BD}`, borderRadius: 999, padding: '7px 13px' }}>{c.autoAssign}</span>
      </div>
      {rows.map((r, i) => (
        <div key={r.name} style={{ marginBottom: i === rows.length - 1 ? 0 : 16 }}>
          <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 16 }}>
            <span style={{ fontWeight: 600, fontSize: 14 }}>{r.name}</span>
            <span style={{ fontWeight: 600, fontSize: 15, color: r.red ? CLAY : INK }}>{r.amt}</span>
          </div>
          <div style={{ fontSize: 12.5, color: MUTED, margin: '3px 0 7px' }}>{r.target}</div>
          <div style={{ height: 6, background: BORDER, borderRadius: 6, overflow: 'hidden' }}>
            <div style={{ height: '100%', width: `${r.pct.toFixed(1)}%`, background: r.red ? CLAY : SAGE, borderRadius: 6 }} />
          </div>
        </div>
      ))}
    </div>
  );
}

function SubsCard(p: CardProps) {
  const { c, locale } = p;
  /* Each subscription bills on a fixed day of the month; `dom` is resolved to the next future
     date at render time, so the dates stay real. The list is sorted as the app sorts its
     subscriptions, the most expensive first, and each line says when the next charge comes in the
     app's word for it (`subscriptions.dateNext`, #2076). */
  /* The American household's: its internet on the 10th, and the four it pays on its Visa. */
  const x = american(locale)
    ? { first: 'Hulu', a: 17.99, internet: 'Xfinity Internet', internetDom: 10, b: 80, gym: 24.99, netflix: 15.49, spotify: 11.99 }
    : german(locale)
      ? { first: 'Adobe Creative Cloud', a: GERMAN_SEPTEMBER.adobe, internet: 'Telekom Internet', internetDom: 5, b: GERMAN_SEPTEMBER.internet, gym: GERMAN_SEPTEMBER.gym, netflix: GERMAN_SEPTEMBER.netflix, spotify: GERMAN_SEPTEMBER.spotify }
      : { first: 'Adobe Creative Cloud', a: 65.4, internet: 'Ziggo Internet', internetDom: 5, b: 49.42, gym: 32.5, netflix: 17.99, spotify: 11.99 };
  const listed = [
    { ch: x.first[0], tint: '#f1e8e2', fg: CLAY, name: x.first, dom: 9, n: x.a },
    { ch: x.internet[0], tint: '#ebf1ee', fg: TEAL, name: x.internet, dom: x.internetDom, n: x.b },
    { ch: letter(locale, c.gym, 'G'), tint: SOFT, fg: SAGE, name: c.gym, dom: 22, n: x.gym },
    { ch: 'N', tint: '#f1e8e2', fg: CLAY, name: 'Netflix', dom: 14, n: x.netflix },
    { ch: 'S', tint: SOFT, fg: SAGE, name: 'Spotify', dom: 28, n: x.spotify },
  ];
  // The month's total is the rows', so the two cannot disagree.
  const perMonth = listed.reduce((sum, r) => sum + r.n, 0);
  const rows = listed
    .map((r) => ({ ...r, amt: money2(p, r.n), due: nextDue(r.dom) }))
    .sort((a, b) => b.n - a.n)
    .map((r) => ({ ...r, when: `${c.dateNext} ${dayMonth(locale, r.due)}` }));
  return (
    <div style={{ ...CARD, padding: '26px 30px' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}><span style={{ fontWeight: 600, fontSize: 16 }}>{c.subsTitle}</span><span style={{ fontSize: 13, fontWeight: 600, color: SAGE, background: SOFT, padding: '5px 11px', borderRadius: 999, whiteSpace: 'nowrap', flex: 'none' }}>{money2(p, perMonth)} {c.perMonth}</span></div>
      {rows.map((r, i) => (
        <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 13, padding: '13px 0', borderTop: '1px solid rgba(40,36,28,.06)' }}>
          <Avatar ch={r.ch} tint={r.tint} fg={r.fg} />
          <div style={{ flex: 1 }}><div style={{ fontWeight: 500, fontSize: 15 }}>{r.name}</div><div style={{ fontSize: 13, color: MUTED }}>{r.when}</div></div>
          <div style={{ fontWeight: 500, fontSize: 15 }}>{r.amt}</div>
        </div>
      ))}
    </div>
  );
}

/* WHAT STOOD OUT, AS INSIGHTS SAYS IT (the owner, 1 October 2026, evening, #1897). This card was
   the report builder: an annual result, PDF · XLSX and "in your inbox". He asked for a new drawing
   and better words for Insights, with the report named briefly and no longer as the main thing, and
   the report is the part of Insights that needs the least explaining. What only Insights does is
   notice the month that ran differently from your own normal and say so in a sentence. So the card
   is the app's own finding 01, the category furthest above its normal in the last whole month, in
   the app's own words (`insightsPage.findings`: the title, the sentence and the note under it). It
   keeps the four blocks of its neighbours: a head, one figure, one drawing, one quiet line.

   THE DRAWING IS THE APP'S FINDING LINE (her Insights brief §5: a sparkline of twelve months with
   an ochre dot on the shown month; `sparkLine` in frontend/src/components/insights/findings.tsx):
   the shown month and the eleven before it as one quiet line in the app's 240 × 48 box, and a gold
   dot on the month. Gold because a finding is the app's ochre mark and not a verdict (below normal
   is often good news). The landing shows what the app draws (#2063): it drew a band, a dashed
   normal, a stem and thirteen initials that no finding in the app has.

   THE THIRTEEN MONTHS ARE THE DEMO'S, and everything else is derived from them by the server's own
   rules, the way a seed drives a card: the normal is the mean of the first twelve
   (`insights.normal_of`), the figure the last month less the normal, and the line the last twelve,
   the finding's own `spark`. So the figure, the sentence and the line cannot disagree. They are
   what `insights_page.build_month` answers for September 2026 on the clock of 1 October 2026, the
   seed day of the other cards: the American household's Shopping on the English page, in dollars;
   the Dutch household's groceries on the Dutch and German pages, in euros.
   backend/tests/test_landing_insights_card.py holds them to the demo, and
   scripts/check_landing_render.mjs holds the rendered card to the app's words and drawing and to
   these rules. As on the Envelope and Pulse cards, the month names follow the calendar while the
   amounts stay at that seed. */
/** Exported for scripts/check_landing_render.mjs, which derives the card's amounts from it.
 *  @public */
export const STOOD_OUT = {
  us: [319.82, 559.35, 402.93, 296.61, 314.61, 268.64, 403.63, 527.01, 185.88, 243.86, 514.86, 534.13, 595.58],
  nl: [319.73, 419.21, 440.17, 378.18, 258.68, 285.8, 296.2, 297.95, 417.86, 325.24, 284.87, 395.84, 446.38],
} as const;

function StoodOutCard(p: CardProps) {
  const { c, locale } = p;
  const us = american(locale);
  const months: readonly number[] = us ? STOOD_OUT.us : STOOD_OUT.nl;
  const name = us ? c.shopping : c.groceries;
  const last = months.length - 1;
  const before = months.slice(0, last);
  const normal = before.reduce((a, b) => a + b, 0) / before.length;
  const diff = months[last] - normal;
  // The last whole month.
  const today = now();
  const shown = new Date(today.getFullYear(), today.getMonth() - 1, 1);
  /* The app's sparkline: the twelve drawn months scaled to their own low and high, the line in the
     top 44 of the 48 so the dot on the month keeps its radius inside. */
  const twelve = months.slice(1);
  const lo = Math.min(...twelve);
  const span = Math.max(...twelve) - lo || 1;
  const ys = twelve.map((v) => 44 - ((v - lo) / span) * 40);
  return (
    <div style={{ ...CARD, padding: '26px 30px 24px' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <span style={{ fontWeight: 600, fontSize: 16 }}>{c.stoodOut}</span>
        <span style={{ fontSize: 14, color: INK3, whiteSpace: 'nowrap' }}>{fmt(locale, shown, { month: 'long', year: 'numeric' })}</span>
      </div>

      {/* THE FIGURE AND HER SENTENCE, both in the app's serif as her findings set them: Newsreader
          500, the opsz-34 cut the hero amount already ships. The figure was Hanken 600 at 44px, the
          loudest number among the story cards, where the app's own figure is serif; at 40px it holds
          the card's lines and height. The sentence keeps no height of its own (the designer,
          5 October 2026, #2129): held to two lines, it left a blank line under the English one, and
          the line follows at its fixed distance, so the card may stand a little lower per language.
          Nor a width: at 380px the Dutch and German broke halfway across the card. */}
      <div style={{ fontFamily: SERIF_DISPLAY, fontWeight: 500, fontSize: 40, color: INK, letterSpacing: '-.01em', lineHeight: 1, marginTop: 22 }}>{`+${money0(p, diff)}`}</div>
      <div style={{ fontFamily: SERIF_DISPLAY, fontWeight: 500, fontSize: 19, lineHeight: 1.3, color: INK, marginTop: 10, textWrap: 'pretty' }}>
        {fill(c.spentMore, { amount: money0(p, diff), name })}
      </div>

      <svg viewBox="0 0 240 48" aria-hidden="true" style={{ display: 'block', width: '100%', height: 'auto', overflow: 'visible', marginTop: 20 }}>
        <path d={ys.map((y, i) => `${i ? 'L' : 'M'}${(i * 240) / 11} ${y}`).join(' ')} fill="none" stroke={INK} strokeOpacity={0.5} strokeWidth={1.4} strokeLinejoin="round" />
        <circle cx={240} cy={ys[ys.length - 1]} r={3.5} fill={GOLD} />
      </svg>

      {/* The note the app writes under a finding. */}
      <div style={{ marginTop: 16, fontSize: 13.5, color: INK3 }}>{fill(c.usually, { amount: money0(p, normal) })}</div>
    </div>
  );
}

/* THE CARD SHOWS WHAT IS THERE TODAY (#1282, owner 23 September 2026). It drew a review queue —
   "3 to review", a confidence bar per row — that has not existed since #1291. Four rows now: three
   Balance filed by itself, each for a reason automatic_filing.py files on — the reader's rule, the
   reader's last correction, a shop its dictionary knows — and one it asks about instead of
   guessing. The third row said "learned from you" until #1282 (a): no model files a row.
   test_landing_says_how_balance_files.py holds the reasons to that module. No percentage
   anywhere: how sure the engine was is its business, not the reader's. */
function MlCard({ c, locale }: CardProps) {
  /* On the English page her shops: a grocer, a gas station and a burrito bar. On the German page the
     same three kinds: a grocer, a filling station, a restaurant chain (#1903). A restaurant and not a
     delivery service: the chip says Essen gehen, going out to eat, which nobody does with Lieferando.
     THE ROW BALANCE ASKS ABOUT IS A PERSON (the designer, 5 October 2026, #2129): it named a web
     shop, which Balance files itself, and a payment to a person is one it never knows. On the
     English page the American household's own: the person it pays by Zelle, whom the demo asks
     about (`demo_household_us._HELD`). On the Dutch page the Dutch household's babysitter, the row
     its demo asks about (`demo_data._HELD`), and on the German page the same person under a German
     name, as the shops became German; Otto and Bol.com stay on the transactions cards. */
  const us = american(locale), de = german(locale);
  const rows = [
    { name: us ? "Trader Joe's" : de ? 'REWE' : 'Albert Heijn', cat: c.groceries, tint: SOFT, fg: SAGE, how: c.mlRule },
    { name: us ? 'Shell' : de ? 'Aral' : 'Q-Park', cat: c.transport, tint: '#f3ede4', fg: OCHRE, how: c.mlMemory },
    us || de
      ? { name: us ? 'Chipotle' : 'Vapiano', cat: c.diningOut, tint: '#f1e8e2', fg: CLAY, how: c.mlShop }
      : { name: 'HelloFresh', cat: c.groceries, tint: SOFT, fg: SAGE, how: c.mlShop },
  ];
  const asked = us ? 'K. Brooks' : de ? 'S. Bauer' : 'S. de Boer';
  const row: CSSProperties = { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, padding: '15px 0', borderTop: '1px solid rgba(40,36,28,.06)' };
  return (
    <div style={{ ...CARD, padding: '28px 30px 22px' }}>
      <div style={{ fontWeight: 600, fontSize: 16, marginBottom: 12 }}>{c.mlTitle}</div>
      {rows.map((r) => (
        <div key={r.name} style={row}>
          <span style={{ display: 'flex', flexDirection: 'column', gap: 4 }}><span style={{ fontWeight: 500, fontSize: 15 }}>{r.name}</span><span style={{ fontSize: 12.5, color: MUTED }}>{r.how}</span></span>
          <span style={{ fontSize: 13, fontWeight: 600, color: r.fg, background: r.tint, padding: '3px 10px', borderRadius: 999, whiteSpace: 'nowrap' }}>{r.cat}</span>
        </div>
      ))}
      <div style={row}>
        <span style={{ display: 'flex', flexDirection: 'column', gap: 4 }}><span style={{ fontWeight: 500, fontSize: 15 }}>{asked}</span><span style={{ fontSize: 12.5, fontWeight: 600, color: MAUVE }}>{c.mlAsks}</span></span>
        <span style={{ fontSize: 13, fontWeight: 600, color: INK2, border: `1px dashed ${BORDER_STRONG}`, padding: '3px 10px', borderRadius: 999, whiteSpace: 'nowrap' }}>{c.mlAsksChip}</span>
      </div>
    </div>
  );
}

/* The install one-liner. It sat under the hero until 2026-09-04 — on the second screen for every
   reader, technical or not; now it lives inside the self-hosted price card, where the people who
   will run it are looking. wget rather than curl: it is on a bare Debian or Ubuntu more often. */
const INSTALL_CMD = 'wget -qO- https://meetbalance.app/install.sh | bash';
/* ─── The price split (the owner, 11 October 2026) ───────────────────────── */
/* One plate: the page's linen on the left, the closing band's green on the right, so the difference
   the subline names — who runs the server — is the picture. The four rows that differ mirror each
   other across the seam with their label on it; the two that are the same (features, open source)
   run across the seam as one band. Every cell carries its own ground rather than the plate one
   gradient, so on a phone (styles.css) the two halves stack whole. */
const SPLIT_MID = `linear-gradient(90deg, ${SURFACE} 50%, ${BAND} 50%)`;
const SPLIT_COLS = 'minmax(0, 1fr) 112px minmax(0, 1fr)';
const SPLIT_ROW_COLS = 'minmax(0, 1fr) 184px minmax(0, 1fr)';
const SPLIT_PILL: CSSProperties = { fontSize: 10.5, fontWeight: 600, letterSpacing: '.13em', textTransform: 'uppercase', color: INK2, background: BG, border: `1px solid ${BORDER_STRONG}`, borderRadius: 999, padding: '6px 13px', whiteSpace: 'nowrap' };
const SPLIT_NAME: CSSProperties = { fontFamily: SERIF_DISPLAY, fontSize: 30, fontWeight: 500, letterSpacing: '-.01em', lineHeight: 1 };
const SPLIT_PRICE: CSSProperties = { fontFamily: SERIF_DISPLAY, fontSize: 88, fontWeight: 400, letterSpacing: '-.03em', lineHeight: 0.95 };

function PriceSplit({ t, cloudPrice, note, terms }: { t: Copy; cloudPrice: ReactNode; note: string; terms: string }) {
  const p = t.pricing;
  const differ = p.rows.slice(0, 4), same = p.rows.slice(4);
  return (
    <div className="price-split" style={{ marginTop: 64, borderRadius: 24, overflow: 'hidden', border: `1px solid ${BORDER}`, boxShadow: '0 40px 80px -48px rgba(40,36,28,.45)' }}>
      <div className="ps-row" style={{ display: 'grid', gridTemplateColumns: SPLIT_COLS }}>
        <div className="ps-self" style={{ background: SURFACE, padding: '56px 40px 40px', display: 'flex', flexDirection: 'column', alignItems: 'flex-end', textAlign: 'right', gap: 16 }}>
          <span style={SPLIT_NAME}>{p.selfName}</span>
          <span className="ps-price" style={SPLIT_PRICE}>{p.selfPrice}</span>
        </div>
        <div className="ps-coin" style={{ background: SPLIT_MID, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <span style={{ width: 60, height: 60, borderRadius: '50%', background: BG, border: `1px solid ${BORDER_STRONG}`, display: 'flex', alignItems: 'center', justifyContent: 'center', fontFamily: SERIF_DISPLAY, fontStyle: 'italic', fontSize: 22, color: GOLD, boxShadow: '0 8px 24px -8px rgba(0,0,0,.35)' }}>{p.or}</span>
        </div>
        <div className="ps-cloud" style={{ background: BAND, color: BG, padding: '56px 40px 40px', display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 16 }}>
          <span style={SPLIT_NAME}>{p.cloudName}</span>
          <span className="ps-price" style={SPLIT_PRICE}>{cloudPrice}</span>
          <span style={{ fontSize: 12.5, lineHeight: 1.55, color: BAND_INK, textWrap: 'pretty' }}>{note}</span>
        </div>
      </div>
      <div role="list">
        {differ.map((r) => {
          // "On our server — technically we can reach it": the clause after the dash goes under it, quieter.
          const [cloud, aside] = r.cloud.split(' — ');
          return (
            <div key={r.label} role="listitem" className="ps-row" style={{ display: 'grid', gridTemplateColumns: SPLIT_ROW_COLS }}>
              <div className="ps-self" data-label={r.label} style={{ background: SURFACE, borderTop: `1px solid ${BORDER}`, display: 'flex', alignItems: 'center', justifyContent: 'flex-end', textAlign: 'right', padding: '22px 4px 22px 40px', fontSize: 16.5, color: INK }}>{r.self}</div>
              <div className="ps-mid" style={{ background: SPLIT_MID, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><span style={SPLIT_PILL}>{r.label}</span></div>
              <div className="ps-cloud" data-label={r.label} style={{ background: BAND, borderTop: '1px solid rgba(243,240,236,.12)', display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 2, padding: '22px 40px 22px 4px', fontSize: 16.5, color: BG }}>
                {cloud}{aside && <span style={{ fontSize: 13.5, color: BAND_INK }}>{aside}</span>}
              </div>
            </div>
          );
        })}
        <div className="ps-same" style={{ position: 'relative', display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: 14, padding: '32px 24px', background: `linear-gradient(90deg, ${BORDER} 50%, rgba(243,240,236,.12) 50%) top / 100% 1px no-repeat, ${SPLIT_MID}` }}>
          <span aria-hidden="true" className="ps-thread" style={{ position: 'absolute', left: 0, right: 0, top: '50%', height: 1, background: `linear-gradient(90deg, transparent, ${GOLD} 20%, ${BAND_GOLD} 80%, transparent)` }} />
          {same.map((r) => (
            <span key={r.label} role="listitem" style={{ position: 'relative', display: 'flex', alignItems: 'center', gap: 14, background: TINT, border: `1px solid ${BORDER_STRONG}`, borderRadius: 999, padding: '11px 22px', boxShadow: '0 10px 30px -14px rgba(0,0,0,.45)' }}>
              <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.13em', textTransform: 'uppercase', color: INK3 }}>{r.label}</span>
              <span style={{ fontFamily: SERIF_DISPLAY, fontSize: 20, color: INK }}>{r.self}</span>
            </span>
          ))}
        </div>
      </div>
      <div className="ps-row" style={{ display: 'grid', gridTemplateColumns: SPLIT_COLS }}>
        <div className="ps-self" style={{ background: SURFACE, padding: '24px 0 44px 40px', display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
          <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.55, color: INK3 }}>{t.install.caption}</p>
          <div id="install" style={{ display: 'flex', alignItems: 'center', gap: 12, background: TINT, border: `1px solid ${BORDER}`, borderRadius: 12, padding: '12px 12px 12px 16px' }}>
            {/* This page ships no monospace of its own; the system stack its other code spots use. */}
            <code style={{ flex: 1, minWidth: 0, font: '400 12.5px/1.6 ui-monospace, Menlo, monospace', color: INK_BODY, overflowWrap: 'anywhere' }}>{INSTALL_CMD}</code>
            <CopyButton text={INSTALL_CMD} label={t.cards.copyCommand} boxed />
          </div>
        </div>
        <div className="ps-coin" style={{ background: SPLIT_MID }} />
        <div className="ps-cloud" style={{ background: BAND, padding: '24px 40px 44px 0', display: 'flex', flexDirection: 'column', gap: 12 }}>
          {/* Until the launch, the line that says Balance Cloud is not open yet (#2073). */}
          <p style={{ margin: 0, display: 'flex', alignItems: 'flex-start', gap: 9, fontSize: 12.5, lineHeight: 1.55, color: BAND_GOLD }}>
            <span aria-hidden="true" style={{ flex: 'none', width: 7, height: 7, marginTop: 5, borderRadius: '50%', border: `1.5px solid ${BAND_GOLD}`, boxSizing: 'border-box' }} />{p.cloudNotOpen}
          </p>
          <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.6, color: BAND_INK, textWrap: 'pretty' }}>{terms}</p>
        </div>
      </div>
    </div>
  );
}

/* ─── The currency switch (#1797) ───────────────────────────────────────────── */
/* Hers, 30 September 2026, and not the page's tokens: the outline and the chosen button's own edge
   are #D1CBBC, the chosen surface #FCFAF6. No green — green is the page's button colour. */
const SWITCH_EDGE = '#D1CBBC';
const SWITCH_SURFACE = '#FCFAF6';
const ARROW_STEP: Record<string, number> = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };

/** € / $ / £ in one outline, at the prices only. A radiogroup: one choice, the arrow keys move it
 *  and the focus with it, and only the chosen button is in the tab order. */
function CurrencySwitch({ label, value, onChange }: { label: string; value: Currency; onChange: (c: Currency) => void }) {
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const onKey = (e: KeyboardEvent, i: number) => {
    const step = ARROW_STEP[e.key];
    if (!step) return;
    e.preventDefault();
    const next = (i + step + CURRENCIES.length) % CURRENCIES.length;
    onChange(CURRENCIES[next]);
    buttons.current[next]?.focus();
  };
  return (
    <div role="radiogroup" aria-label={label}
      style={{ display: 'inline-flex', gap: 2, height: 30, padding: 2, boxSizing: 'border-box', border: `1px solid ${SWITCH_EDGE}`, borderRadius: 999 }}>
      {CURRENCIES.map((c, i) => {
        const on = c === value;
        return (
          <button key={c} ref={(el) => { buttons.current[i] = el; }} type="button" role="radio" aria-checked={on} tabIndex={on ? 0 : -1}
            onClick={() => onChange(c)} onKeyDown={(e) => onKey(e, i)}
            style={{ minWidth: 36, padding: 0, border: `1px solid ${on ? SWITCH_EDGE : 'transparent'}`, borderRadius: 999, background: on ? SWITCH_SURFACE : 'transparent', color: on ? INK : INK3, fontFamily: 'inherit', fontSize: 13, fontWeight: 500, lineHeight: 1, cursor: 'pointer' }}>
            {symbolOf(c)}
          </button>
        );
      })}
    </div>
  );
}

/* ─── Feature section (alternating, with animation hooks) ─────────────────── */
/** One story: its words, its card, and what stands under its text. Not its side — see `Stories`. */
type Story = { id?: string; lead?: boolean; badge: string; head: string; italic: string; body: string; card: ReactNode; extra?: ReactNode };

function Section({ id, lead, badge, head, italic, body, card, reverse, extra }: Story & { reverse?: boolean }) {
  const text = (
    <div className="feat-text">
      {/* HER EYEBROW, not a pill. The delivered sections set this line plain, in --c-text-muted,
          and a page carrying both treatments reads as two designs. `tint` and `fg` went with the
          pill: they coloured nothing else. The heading's italic is ochre, as every italic on
          the page but the green band's (her answer of 24 September): the rotation of sage, clay
          and teal pointed at nothing on the page, and the rhythm already comes from the screens. */}
      <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.13em', textTransform: 'uppercase', color: INK3 }}>{badge}</span>
      <h2 className="dh" style={{ fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: lead ? 56 : 46, lineHeight: 1.05, letterSpacing: '-.02em', margin: '24px 0 0' }}>{head}<br /><em style={{ color: GOLD }}>{italic}</em></h2>
      <p style={{ fontSize: 17, lineHeight: 1.65, color: INK2, maxWidth: 440, margin: '22px 0 0' }}>{body}</p>
      {extra}
    </div>
  );
  const viz = <div className="feat-viz">{card}</div>;
  return (
    <div id={id} className="feature-row sec" style={{ padding: '130px 96px 0' }}>
      <div className="two-col" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 80, alignItems: 'center' }}>
        {reverse ? <>{viz}{text}</> : <>{text}{viz}</>}
      </div>
    </div>
  );
}

/** THE FIVE STORIES, in their order (the owner, 11 October 2026: a calmer page that tells one story).
 *  Internal transfers first and set larger, `lead`: it is what no other app does. Then envelopes,
 *  subscriptions, insights and filing. Bank sync, the spending pulse and open source left as stories:
 *  the statement story above already shows the sync and the import, the board shows the pulse, and
 *  open source is a shared row of the prices. Exported for `scripts/check_landing_render.mjs`.
 *  @public */
export function storyList(t: Copy, locale: Locale): Story[] {
  // The page's own currency, never the switch's: the switch changes the prices only (#1877).
  const m = { locale, currency: currencyForPage(locale) };
  return [
    // `#how` is the header's How it works: the first story is where how it works begins.
    { id: 'how', lead: true, ...t.sections[1], card: <TransferCard c={t.cards} {...m} /> },
    { ...t.sections[2], card: <EnvelopeCard c={t.cards} {...m} /> },
    { ...t.sections[3], card: <SubsCard c={t.cards} {...m} /> },
    { ...t.sections[5], card: <StoodOutCard c={t.cards} {...m} /> },
    { ...t.sections[6], card: <MlCard c={t.cards} {...m} /> },
  ];
}

/** THE SIDE FOLLOWS THE PLACE, for all five (the designer, 30 September 2026, #1822): text on the
 *  left on the first story, then turn and turn about. Open source stood on `reverse` by hand, which
 *  held only while exactly seven stories stood above it; her proof is to take one away and see every
 *  story below it change side. Exported for the same gate as `storyList`.
 *  @public */
export function Stories({ stories }: { stories: Story[] }) {
  return <>{stories.map((s, i) => <Section key={s.badge} {...s} reverse={i % 2 === 1} />)}</>;
}

/* ─── "Everything included" feature grid data ─────────────────────────────── */
/* Structural metadata for the feature grid; the localized name + body come from
   copy.ts (t.tiles), matched by index — keep this in the same order as t.tiles. */
/* Which tiles sit under which heading, as ranges into `t.tiles` — the titles come from
   `t.tileGroups` by index. Ranges rather than a per-tile key because the tile order in copy.ts
   is already thematic; a range cannot drift out of step with it the way a repeated label can. */
// The scenario tile left with #1393 (the feature is off, and it redraws no projection when on),
// so the third group holds one tile fewer and the fourth moves up by one.
const TILE_GROUPS: [number, number][] = [[0, 5], [6, 13], [14, 22], [23, 32]];

/** THE AIR ABOVE THE SECTION HEADINGS AT THE BOTTOM — "Every feature you need." and "Two options."
 *  (a third, the comparison, left with #1282) — and it is one number because the owner asked for one. Measured before: those
 *  three joins stood at 160, 200 and 188, which is not a rhythm but the arithmetic of two
 *  conventions meeting. The page's older sections hang their space on the TOP only (bottom 0), her
 *  delivered ones carry it on both sides, so a gap is `previous bottom + next top` in her half and
 *  just `next top` in the older one.
 *
 *  Hence the two derived values below rather than three literals: SECTION_AIR is the gap a reader
 *  actually sees, and the top padding of each of her sections is it MINUS the 96 the section above
 *  already contributes. Change this one number and all three joins move together.
 *
 *  200 rather than 160 or 188 because it is the value that leaves her pricing block exactly as
 *  drawn (104 + 96 = 200) and errs toward air, which is the direction asked for twice.
 *
 *  NOT TOUCHED, deliberately: "how it works" and the nine feature rows keep their own 110/130 —
 *  the owner named these three and only these three. Nor the closing band and the footer, whose
 *  padding is the inside of their own plate rather than a gap between sections. */
const SECTION_AIR = 200;
/** What the section above already gives: her sections all carry `padding-bottom: 96`. */
const SECTION_AIR_BELOW = 96;
const FEATURES_AIR = SECTION_AIR;

/* ─── Page ────────────────────────────────────────────────────────────────── */
/* The amount under the sign — illustration, exactly as delivered, and the pill above it says so
   in words. Her revision of 7 September replaced the single caption line with this trio and
   dropped the day count. On the English page the same figure is in dollars, written the English way
   (`HERO_FREE_FIGURE`, #1857), and stays in dollars whatever the switch at the prices shows (#1877);
   Dutch keeps this, and German writes it through the cards' formatter, "1.842 €" (the designer,
   5 October 2026, #2129). */
const HERO_FREE = '\u20AC 1.842';
const HERO_FREE_FIGURE = 1842;

/** THE ONE NUMBER FOR THE AIR BETWEEN THE HEADER AND THE SIGN, and it is the owner's, not hers.
 *  Her v1 puts the canvas 24px under the header and her v2 tightens it to 8; he read both as too
 *  close. Raising it here keeps the WORDS where she drew them, because the text column's own top
 *  padding is derived from it below — move this and only the sign moves. */
const HERO_SIGN_AIR = 48;
/** Her left column starts 120px below the header. That distance is hers and does not follow the air. */
const HERO_WORDS_TOP = 120;

/** THE HEADLINE'S SIZE, PER LANGUAGE, AND MEASURED (#1282). Her hero sets 74px for "All your
 *  accounts, / one overview." — a line that fitted her 660px column. The owner's hero of 21 September
 *  is longer, and at 74 it measured 776px in English, 751 in Dutch and 940 in German: past the column
 *  and into the sign. So the size is the largest that holds each language on its two lines in that
 *  column — one size for the two that are close, a smaller one for German. The share card follows
 *  the same measurement at its own width (`OG_HEAD_SIZE`). Hers to redraw; filed as a question.
 *  English is back on her 74 with its head of 30 September 2026 (#1822): "before you spend it."
 *  measured 548px at 1440, inside her 660, and "See what's left" 440. */
const HERO_HEAD_SIZE: Record<Locale, number> = { en: 74, nl: 62, de: 51 };
const OG_HEAD_SIZE: Record<Locale, number> = { en: 60, nl: 60, de: 50 };

/** `{month}` in the reader's own language, from their own clock, so the example cannot go stale. */
function heroMonth(template: string, locale: Locale, now = new Date()): string {
  return template.replace('{month}', now.toLocaleDateString(locale, { month: 'long' }));
}

/** What the untangling story needs from the page: its words, the page's money and dates, and the
    hero's figure and label, so the story ends on the number the hero shows. */
function untangleProps(t: Copy, locale: Locale) {
  const m: AmountStyle = { locale, currency: currencyForPage(locale) };
  const d = now();
  const year = d.getFullYear(), month = d.getMonth();
  const account = american(locale) ? '····4821' : german(locale) ? 'DE89 3704 0044 0532 0130 00' : 'NL91 ABNA 0417 1643 00';
  /* ONE FORMATTER OF EACH KIND for the whole story, written exactly as `money2`, `money0` and
     `dayMonth` write: the story formats some fifty amounts and dates, and a new Intl formatter for
     each cost the phone's first render tens of milliseconds (Lighthouse, mobile). */
  const pattern = withSign(m, 'X');
  const cents = new Intl.NumberFormat(INTL[locale], { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const whole = new Intl.NumberFormat(INTL[locale], { minimumFractionDigits: 0, maximumFractionDigits: 0 });
  const days = new Intl.DateTimeFormat(INTL[locale], { day: 'numeric', month: 'short' });
  return {
    u: t.untangle, c: t.cards, freeLabel: heroMonth(t.hero.freeLabel, locale), total: HERO_FREE_FIGURE,
    account: { name: t.cards.currentAccount, number: account },
    month: { firstWeekday: (new Date(year, month, 1).getDay() + 6) % 7, days: new Date(year, month + 1, 0).getDate() },
    money: (n: number) => pattern.replace('X', cents.format(n)), money0: (n: number) => pattern.replace('X', whole.format(Math.round(n))),
    date: (day: number) => days.format(new Date(year, month, day)),
  };
}

/* ─── Open Graph share card (1200×630) ───────────────────────────────────────
   Rendered on its own at /?og and screenshotted by scripts/gen-og-image.mjs into
   public/og-image.png. Built from the same tokens/brand mark as the page so the
   social card can never drift from the live design. Keep it exactly 1200×630 —
   the size is declared in the og:image meta tags and must match. */
export function OgCard({ copy, locale }: { copy: Copy; locale: Locale }) {
  return (
    <div className="og-card" style={{ position: 'relative', width: 1200, height: 630, overflow: 'hidden', background: BG, color: INK, fontFamily: "'Hanken Grotesk', sans-serif" }}>
      {/* THE SIGN, not the capsule bars. The card advertises the hero, and the hero stopped
          drawing bars on 7 September — a share image showing a chart the page no longer has is a
          promise the page does not keep. `still` because this is screenshotted, not watched. */}
      <div style={{ position: 'absolute', right: 64, top: 128, width: 400 }}>
        <HeroSign still />
      </div>
      {/* logo, top-left */}
      <div style={{ position: 'absolute', top: 60, left: 64, display: 'flex' }}><Lockup size={30} /></div>
      {/* launching-soon pill, top-right */}
      <div style={{ position: 'absolute', top: 62, right: 64, display: 'inline-flex', alignItems: 'center', gap: 10, background: SURFACE, border: `1px solid ${HAIR}`, borderRadius: 999, padding: '9px 17px', fontSize: 18, fontWeight: 600, color: INK2 }}>
        <span style={{ width: 9, height: 9, borderRadius: '50%', background: SAGE }} />{copy.og.badge}
      </div>
      {/* headline */}
      <h1 style={{ position: 'absolute', left: 64, top: 172, margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: OG_HEAD_SIZE[locale], lineHeight: 1.02, letterSpacing: '-.022em', color: INK, whiteSpace: 'nowrap' }}>{copy.og.head1}<br /><em style={{ color: GOLD }}>{copy.og.headItalic}</em></h1>
      {/* subtitle — the concise hero tagline (per locale); the longer og.sub is the
          page meta description, which would overflow this fixed 1200×630 card. */}
      <p style={{ position: 'absolute', left: 66, top: 172 + Math.round(OG_HEAD_SIZE[locale] * 2.04) + 56, margin: 0, maxWidth: 620, fontSize: 23, lineHeight: 1.45, color: INK2 }}>{copy.hero.sub}</p>
      {/* url */}
      <div style={{ position: 'absolute', left: 66, bottom: 48, fontSize: 22, fontWeight: 500, color: MUTED }}>meetbalance.app</div>
    </div>
  );
}

/** `currency` is where the page starts; without it, the page's own (`currencyForPage`, prices.ts).
    `country` is the reader's (ISO 3166-1 alpha-2) where something knows it — nothing does yet —
    and it picks the payment line; without it the page's language does (`paymentRoute`, #1888). */
export default function App({ locale, currency: start, country }: { locale: Locale; currency?: Currency; country?: string }) {
  const rootRef = useRef<HTMLDivElement>(null);
  const t = COPY[locale] ?? COPY.en;

  /* THE CURRENCY OF THE PAGE (#1857): the page's language picks it — English dollars, Dutch and
     German euros — so the prerendered HTML already carries it and nothing is swapped on load.
     `currency` is the PRICES' currency: the switch (#1797, English only: Dutch and German write
     their € prices out) changes the price column and nothing else (the owner, 1 October 2026,
     #1877) — the hero, the board and the story cards stay in the page's own — and keeps nothing:
     a reload starts over. */
  const [currency, setCurrency] = useState<Currency>(() => start ?? currencyForPage(locale));
  const cloud = cloudPrices(currency);
  const priceVars = { year: cloud.year, perMonth: cloud.perMonthYearly, month: cloud.month, saves: cloud.saves, payment: t.pricing.payment[paymentRoute(locale, country)] };

  /* The Cloud card's "what limits that" disclosure — see the pricing section. */
  const [limitsOpen, setLimitsOpen] = useState(false);
  // Stable, so the story builds its words once (`Untangle` calls it a task after the first render).
  const [makeUntangle] = useState(() => () => untangleProps(t, locale));

  useEffect(() => {
    // Skip animations under the build-time prerenderer so the captured HTML is the
    // final, fully-visible state — not a mid-animation / opacity:0 frame.
    if (typeof window !== 'undefined' && (window as { __PRERENDER__?: boolean }).__PRERENDER__) return;
    const root = rootRef.current;
    if (!root) return;
    const q = <T extends Element>(sel: string) => Array.from(root.querySelectorAll<T>(sel));

    // Everything this effect starts, so the cleanup can stop all of it — GSAP's `ctx.revert()`.
    const animations: Animation[] = [];
    const stops: Array<() => void> = [];
    const add = (made: Animation[]) => animations.push(...made);

    // On load, in reading order.
    add(revealFrom(q('.hero-headline'), { y: 28 }, { duration: 1.0, ease: EASE.power3Out, delay: 0.55 }));
    add(revealFrom(q('.hero-sub'), { y: 20 }, { duration: 0.9, ease: EASE.power3Out, delay: 0.72 }));
    add(revealFrom(q('.hero-cta'), { y: 16 }, { duration: 0.8, ease: EASE.power3Out, delay: 0.88 }));

    // On scroll: a group revealed when its own section reaches the given point of the viewport.
    const onSection = (triggerSel: string, targetSel: string, fraction: number, opts: Parameters<typeof revealFrom>[2], from: Parameters<typeof revealFrom>[1]) => {
      const trigger = root.querySelector(triggerSel);
      if (!trigger) return;
      stops.push(onScrollInto(trigger, fraction, () => add(revealFrom(q(targetSel), from, opts))));
    };
    onSection('.feature-grid', '.feature-tile', 0.85, { duration: 0.65, ease: EASE.power3Out, stagger: 0.045 }, { y: 24 });

    q<HTMLElement>('.feature-row').forEach((el, i) => {
      const dir = i % 2 === 0 ? -24 : 24;
      const textEl = el.querySelector<HTMLElement>('.feat-text');
      const vizEl = el.querySelector<HTMLElement>('.feat-viz');
      stops.push(onScrollInto(el, 0.78, () => {
        if (textEl) add(revealFrom([textEl], { x: dir }, { duration: 1.0, ease: EASE.power3Out }));
        if (vizEl) add(revealFrom([vizEl], { x: -dir }, { duration: 1.0, ease: EASE.power3Out, delay: 0.1 }));
      }));
    });

    return () => {
      stops.forEach((stop) => stop());
      animations.forEach((a) => a.cancel());
    };
  }, []);

  return (
    <div className="lp-page" ref={rootRef} style={{ background: BG, color: INK }}>
      <div className="lp" style={{ width: '100%', maxWidth: 1440, margin: '0 auto', fontFamily: "'Hanken Grotesk', sans-serif" }}>

        <Header locale={locale} nav={t.nav} page="home" onPickLocale={rememberLocale} />

        {/* HERO — her delivered `balance-landing-hero`, 7 September 2026.
            Two columns: the words on the page's own 64px gutter, the sign on the right. Her frame
            is 1440x900 with a 96px gutter; the header here keeps its 64 and the headline follows
            it, because what her drawing encodes is that the h1 starts on the SAME edge as the
            wordmark above it, not the number 96.

            Every colour below is an app token (see theme.ts) — the delivery turned out to be drawn
            in the product's own palette rather than proposing one. The exception is GOLD, which is
            hers: the italic line and the level in the sign are the same gold, which is the whole
            reason the second line is not sage any more.

            The badge dot does not pulse. It did before; her component draws a plain 8px circle
            and animates the SIGN instead, and two things pulsing above the fold is one too many.
            The keyframes that drove it went with it. */}
        <div className="hero-row" style={{ position: 'relative', display: 'flex', alignItems: 'flex-start', padding: `${HERO_SIGN_AIR}px 50px 75px 96px` }}>
          <div className="hero-words" style={{ flex: '0 0 auto', width: 660, paddingTop: HERO_WORDS_TOP - HERO_SIGN_AIR, display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 28 }}>
            <div className="hero-cta" style={{ display: 'flex', alignItems: 'center', gap: 9, fontSize: 14, fontWeight: 500, color: INK2 }}>
              <span style={{ width: 8, height: 8, borderRadius: '50%', background: SAGE }} />{t.hero.badge}
            </div>
            <h1 className="hero-headline" style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: HERO_HEAD_SIZE[locale], lineHeight: 1.02, letterSpacing: '-.022em', color: INK, whiteSpace: 'nowrap' }}>
              {t.hero.head1}<br /><em style={{ color: GOLD }}>{t.hero.headItalic}</em>
            </h1>
            <p className="hero-sub" style={{ margin: 0, maxWidth: 460, fontSize: 17.5, lineHeight: 1.55, color: INK2, textWrap: 'pretty' }}>{t.hero.sub}</p>
            <div className="hero-cta cta-row" style={{ display: 'flex', alignItems: 'center', gap: 14, marginTop: 6 }}>
              {/* THE BAND'S GREEN, not SAGE. The page opens and closes on the same green now —
                  the owner's call, and it makes the two buttons that say "install" and "try it"
                  one colour instead of two shades of one. */}
              {DEMO_LINKED && (
              <a className="btn" href={DEMO_URLS[locale]} target="_blank" rel="noopener noreferrer" data-umami-event="demo" style={{ display: 'inline-flex', alignItems: 'center', gap: 11, height: 54, padding: '0 30px 0 26px', borderRadius: 999, background: BAND, fontSize: 16.5, fontWeight: 500, color: SURFACE }}>
                <Mark h={14.72} stroke={SURFACE} sw={6} />{t.hero.ctaPrimary}<Arrow />
              </a>
              )}
              <a className="btn" href="#install" style={{ display: 'inline-flex', alignItems: 'center', height: 54, padding: '0 30px', borderRadius: 999, fontSize: 16.5, fontWeight: 500, ...(DEMO_LINKED ? { background: 'transparent', border: `1px solid ${BORDER_STRONG}`, color: INK } : { background: BAND, color: SURFACE }) }}>{t.hero.ctaSecondary}</a>
            </div>
          </div>
          <div className="hero-sign" style={{ flex: '0 0 auto', width: 620, marginLeft: 'auto' }}>
            <HeroSign />
            {/* Her revision of 7 September. The pill is an honesty marker, not decoration: it says
                in words that the figure below is an example and not the reader's own money. */}
            <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 9 }}>
              <Pill>{t.hero.exampleBadge}</Pill>
              <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.11em', textTransform: 'uppercase', color: INK3 }}>{heroMonth(t.hero.freeLabel, locale)}</span>
              <span className="hero-free" style={{ fontFamily: SERIF_DISPLAY, fontSize: 34, fontWeight: 500, letterSpacing: '-.015em', lineHeight: 1, color: INK }}>{t.pricing.currency ? amountIn(currencyForPage(locale), HERO_FREE_FIGURE) : german(locale) ? money0({ locale, currency: 'EUR' }, HERO_FREE_FIGURE) : HERO_FREE}</span>
            </div>
          </div>
          {/* THE SCROLL HINT (her v3). It says two things at once — there is more below, and this
              is a thing you can click. Her frame hangs it off the canvas's BOTTOM EDGE (her hint
              top 786 against her canvas bottom 788), so it is positioned against `SIGN_HEIGHT`
              rather than against a number, and it follows the air knob without being told.

              Her `href` was `#how-it-works`. Since 24 September 2026 it goes where the header's first
              link goes (owner): to the three questions, `#questions`, which carries the
              `scroll-margin-top` that clears the sticky header. The label is `nav.questions`, the
              header's own word — a second copy of it would be a second thing to keep true. */}
          <a className="hero-scroll lnk" href="#questions" style={{ position: 'absolute', left: 96, top: HERO_SIGN_AIR + SIGN_HEIGHT - 2, display: 'inline-flex', flexDirection: 'column', alignItems: 'flex-start', gap: 12 }}>
            <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.11em', textTransform: 'uppercase' }}>{t.nav.questions}</span>
            <span aria-hidden="true" style={{ position: 'relative', display: 'block', width: 1, height: 44, background: BORDER_STRONG, overflow: 'hidden' }}>
              <span className="hero-drip" style={{ position: 'absolute', left: 0, top: 0, width: 1, height: 44, background: GOLD, transformOrigin: 'center top' }} />
            </span>
          </a>
        </div>

        {/* YOUR STATEMENT, UNTANGLED (the owner's concept A, 11 October 2026): a bank statement as the
            bank exports it, untangled on scroll into the hero's own figure; the board below is the app's
            real screen, with the live demo's household on it, as its caption says. The page's currency
            and formats, as the story cards'. */}
        <Untangle make={makeUntangle} />

        {/* THE PRODUCT, RIGHT UNDER THE PROMISE (#1282: the hero, then the product). The live demo's
            own board, captured per language so the Dutch page does not show an English screen; the
            English page's is the American household's in dollars, whatever the switch at the prices
            shows (#1877: `boardImage` and its stand-in in prices.ts; landing/scripts/capture-board.mjs
            makes the images) —
            August, because it is a whole month, and cropped to the cards: the two notices above them
            are about the demo's own box, not about anyone's money. The caption says the household
            is invented, the honesty the hero's example pill already keeps.

            IN ZEN, AND WITHOUT A FRAME (the designer, 24 September 2026, on the owner's decision).
            Every card already has its own edge; the border, radius and shadow here put a second one
            around them. The cards now stand on the page's own linen: the image carries the cards
            alone, on a transparent ground, because the app's own ground is a gradient that showed
            between and under them. 1248 CSS px, the width the board has in the app at 1440 and the
            column's width here, so the smallest text is the app's size; captured at 2x, so sharp. */}
        <div className="board-shot" style={{ padding: '24px 96px 0' }}>
          <img src={boardImage(locale)} alt={t.board.alt} width={1248} height={435} loading="lazy" decoding="async"
            style={{ display: 'block', width: '100%', height: 'auto' }} />
          {/* The board's figures are the demo household's own, not the story's above it (the owner,
              11 October 2026): the caption says so, under the story's own example label. */}
          {/* THE THREE QUESTIONS, UNDER THE BOARD THAT ANSWERS THEM (the owner, 11 October 2026). They
              were their own section with their own plate; here they read as the board's caption.
              `#questions` stays, so the hero's hint still lands on them. */}
          <div id="questions" className="q-row" style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 40, marginTop: 44, paddingTop: 28, borderTop: `1px solid ${BORDER}` }}>
            {t.questions.items.map((it) => (
              <div key={it.q} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.13em', textTransform: 'uppercase', color: INK3 }}>{it.where}</span>
                <h3 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontSize: 24, fontWeight: 400, letterSpacing: '-.01em', lineHeight: 1.2 }}>{it.q}</h3>
                <p style={{ margin: 0, fontSize: 14.5, lineHeight: 1.6, color: INK2, textWrap: 'pretty' }}>{it.a}</p>
              </div>
            ))}
          </div>
          <p style={{ margin: '24px 0 0', display: 'flex', flexWrap: 'wrap', justifyContent: 'center', alignItems: 'center', gap: 10, fontSize: 12.5, color: INK3, textAlign: 'center' }}><Pill>{t.untangle.example}</Pill>{t.board.caption}</p>
        </div>

        {/* FEATURE SECTIONS. `#features` is NOT here, and that is the point: the nav link is the
            word "Features", and what a reader means by it is the list of them — her *Everything
            included* band below, headed "Every feature you need." These nine are the STORIES, one
            screen each, and landing at the top of the first one is landing in the middle of a
            paragraph about transactions. The owner asked for the jump to reach the band; the
            anchor sits on it.

            EIGHT, NOT ELEVEN (the designer, 24 September 2026, on the owner's decision that the
            landing says each thing once): cashflow and budgets, forecasts and alerts, and portfolio
            and net worth went — they said the three questions a second time. The rest keep their
            order, and still alternate sides — Open source, the eighth, included (`Stories`). */}
        <Stories stories={storyList(t, locale)} />

        {/* EVERYTHING INCLUDED — her `balance-landing-functies` delivery, 7 September 2026.
            Four bands, and the names ARE the list: clicking one puts its description in the left
            column, always in the same spot, so nothing on the page shifts as you read down it.
            Her own note on the component says exactly that, and it is the reason the description
            block carries a min-height rather than growing.

            NO SCREENSHOTS. The dashboard showcase that stood above this grid is gone with her
            redesign — see the commit message for what that leaves orphaned. */}
        <div
          id="features"
          className="sec feature-sec"
          style={{ padding: `${FEATURES_AIR}px 96px ${SECTION_AIR_BELOW}px` }}
        >
          <div className="feature-top" style={{ display: 'grid', gridTemplateColumns: '340px minmax(0, 1fr)', gap: 56, alignItems: 'end', paddingBottom: 44 }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.13em', textTransform: 'uppercase', color: INK3 }}>{t.everything.badge}</span>
              {/* Her href is `#demo`, a placeholder in a frame with no page around it. The demo is
                  a real address and the hero's primary button already points at it. */}
              {DEMO_LINKED && (
              <a className="btn" href={DEMO_URLS[locale]} target="_blank" rel="noopener noreferrer" data-umami-event="demo"
                style={{ display: 'inline-flex', alignItems: 'center', gap: 10, height: 46, padding: '0 24px 0 20px', borderRadius: 999, border: `1px solid ${BORDER_STRONG}`, background: TINT, color: INK, fontSize: 14.5, fontWeight: 500, width: 'fit-content' }}>
                <Mark h={13.08} stroke={INK} sw={6} />{t.hero.ctaPrimary}<Arrow />
              </a>
              )}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
              <h2 className="sec-head" style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontSize: 54, fontWeight: 400, letterSpacing: '-.022em', lineHeight: 1.04 }}>
                {t.everything.head}<br /><em style={{ color: GOLD }}>{t.everything.headItalic}</em>
              </h2>
              <p style={{ margin: 0, maxWidth: 620, fontSize: 16, lineHeight: 1.55, color: INK2, textWrap: 'pretty' }}>{t.everything.sub}</p>
            </div>
          </div>

          {/* THE NAMES, AND NOTHING ELSE (the owner, 11 October 2026: rest). The four bands with a
              description per name went: the stories above already explain what matters, and the
              live demo explains the rest. Four quiet columns, each group's names as one run. */}
          <div className="feature-cols" style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 40, paddingTop: 32, borderTop: `1px solid ${BORDER}` }}>
            {TILE_GROUPS.map(([from, to], g) => (
              <div key={g} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <span style={{ fontFamily: SERIF_DISPLAY, fontSize: 20, fontWeight: 500, letterSpacing: '-.01em', lineHeight: 1.2 }}>{t.tileGroups[g]}</span>
                <span style={{ fontSize: 13.5, lineHeight: 1.75, color: INK3, textWrap: 'pretty' }}>{t.tiles.slice(from, to + 1).map((tile) => tile.name).join(' · ')}</span>
              </div>
            ))}
          </div>
        </div>

        {/* PRICING */}
        {/* PRICING — her `balance-landing-onderkant` delivery, 7 September 2026.
            The cards lose their boxes: two columns separated by a 1px rule, each headed by a name,
            a dotted leader and the price. Her whole bottom-of-page palette is the product's own
            except the closing band — see theme.ts. */}
        <div id="pricing" className="sec" style={{ padding: `${SECTION_AIR - SECTION_AIR_BELOW}px 96px ${SECTION_AIR_BELOW}px` }}>
          <div style={{ position: 'relative', display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
            <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.13em', textTransform: 'uppercase', color: INK3 }}>{t.pricing.badge}</span>
            <h2 className="sec-head" style={{ margin: '18px 0 0', fontFamily: SERIF_DISPLAY, fontSize: 52, fontWeight: 400, letterSpacing: '-.02em', lineHeight: 1.05, textAlign: 'center' }}>
              {t.pricing.head} <em style={{ color: GOLD }}>{t.pricing.headItalic}</em>
            </h2>
            <p style={{ margin: '16px 0 0', fontSize: 16, lineHeight: 1.55, color: INK2, textAlign: 'center' }}>{t.pricing.both}</p>
            {/* THE CURRENCY, AT THE PRICES AND NOWHERE ELSE (the designer, 30 September 2026): in the
                head, right, its foot level with the subline's. Narrower than 1100 it stands under
                the subline instead (styles.css) — her frame is 1440 and says nothing narrower. */}
            {t.pricing.currency && (
              <div className="price-currency" style={{ position: 'absolute', right: 0, bottom: 0 }}>
                <CurrencySwitch label={t.pricing.currency.label} value={currency} onChange={setCurrency} />
              </div>
            )}
          </div>

          <PriceSplit t={t}
            cloudPrice={<>{fill(t.pricing.cloudPrice, priceVars)} <span style={{ fontSize: 24, color: BAND_INK }}>{t.pricing.cloudPer}</span></>}
            note={fill(t.pricing.cloudPriceNote, priceVars)} terms={fill(t.pricing.cloudTerms, priceVars)} />
          {/* THE BANK LINE (the designer, 30 September 2026, #1822): both routes and the import in
              one paragraph, the same for every English reader whatever the currency. Two lines at
              1440, balanced; a short Dutch or German line stays one. */}
          <p className="bank-line" style={{ margin: '22px auto 0', maxWidth: 720, fontSize: 12.5, lineHeight: 1.6, color: INK3, textAlign: 'center', textWrap: 'balance' }}>{t.pricing.bankKey}</p>

          {/* The two halves of the privacy argument, side by side. They were one `pre-line` block
              whose break carried the turn; her layout makes that turn structural instead. */}
          <div className="price-notes" style={{ marginTop: 56, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 56, paddingTop: 26, borderTop: `1px solid ${BORDER}` }}>
            <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.7, color: INK2, textWrap: 'pretty' }}>{t.pricing.privacySelf}</p>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'flex-start' }}>
              <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.7, color: INK2, textWrap: 'pretty' }}>{t.pricing.privacyCloud}</p>
              {/* WHAT LIMITS IT IS FOLDED, NEVER DROPPED. Her revision ends the visible text at the
                  concession — "technically we can reach it" — and puts the rest behind this. Her
                  export gives the control no destination at all, so it discloses in place: the
                  sentences it reveals are the ones that make the concession bearable, and a page
                  that takes money cannot keep the admission and lose its limits.
                  Rendered always and merely `hidden`, so the prerender carries it into view-source
                  and every reader and index still meets the whole argument. */}
              <button type="button" onClick={() => setLimitsOpen((v) => !v)} aria-expanded={limitsOpen}
                style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: 0, border: 'none', background: 'none', fontFamily: 'inherit', fontSize: 13, fontWeight: 500, color: SAGE, cursor: 'pointer' }}>
                {t.pricing.privacyCloudLink}
                {/* A DRAWN CHEVRON, NOT AN ARROW CHARACTER, and both halves of that matter.
                    U+2197 (the north-east arrow this used to print) carries an emoji presentation
                    by default on iOS and Android, so a control that reads as a hairline glyph on
                    a desktop arrived on a tablet as a full-colour emoji — reported from the
                    owner's own device. U+2191 beside it has no emoji form, which is why only one
                    of the two states was ever ugly; a variation selector would fix the symptom
                    and leave the next arrow character to find the same trap.
                    And the shape was wrong before the font was: this button DISCLOSES in place —
                    it has no destination — while a north-east arrow is the standing promise that
                    a link leaves the page. A chevron says open and closed, which is what it does.
                    Same drawing and stroke as the header's language menu, one rotation apart. */}
                <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                  strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"
                  style={{ transform: limitsOpen ? 'rotate(180deg)' : undefined, transition: 'transform .15s ease' }}>
                  <path d="M6 9l6 6 6-6" />
                </svg>
              </button>
              <p hidden={!limitsOpen} style={{ margin: 0, fontSize: 13.5, lineHeight: 1.7, color: INK2, textWrap: 'pretty' }}>{t.pricing.privacyCloudMore}</p>
            </div>
          </div>
        </div>

        {/* FOUNDING, AS ONE QUIET LINE UNDER THE PRICES (the owner, 11 October 2026). Balance Cloud is not
            open yet, so this is where helping it get built belongs. It names no amount: the founding
            amounts went with the founding checkout (#2604, the owner's choice A), and its one button
            leads to the founding page. */}
        {t.founding && (
          <div id="founding" className="sec" style={{ padding: '24px 96px 120px' }}>
            <div className="founding-strip" style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) auto', gap: 48, alignItems: 'center', padding: '44px 0', borderTop: `1px solid ${BORDER}`, borderBottom: `1px solid ${BORDER}` }}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.13em', textTransform: 'uppercase', color: INK3 }}>{t.nav.founding}</span>
                <h2 className="sec-head" style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontSize: 40, fontWeight: 400, letterSpacing: '-.02em', lineHeight: 1.08 }}>{t.founding.hero.head} <em style={{ color: GOLD }}>{t.founding.hero.headItalic}</em></h2>
                <p style={{ margin: 0, maxWidth: 520, fontSize: 15, lineHeight: 1.6, color: INK2, textWrap: 'pretty' }}>{t.founding.today.intro}</p>
              </div>
              <div className="founding-amounts" style={{ display: 'flex', flexWrap: 'wrap', gap: 12, justifyContent: 'flex-end', alignItems: 'center' }}>
                <a className="btn" href={FOUNDING_URLS[locale]} data-umami-event="founding" style={{ display: 'inline-flex', alignItems: 'center', gap: 11, height: 54, padding: '0 26px', borderRadius: 999, background: BAND, color: SURFACE, fontSize: 15.5, fontWeight: 500 }}>{t.nav.founding}<Arrow /></a>
              </div>
            </div>
          </div>
        )}

        <ClosingBand locale={locale} copy={t} page="home" onPickLocale={rememberLocale} />

        {/* WAITLIST — absent until the legal side is done; see WAITLIST_ENABLED in config.ts.
            The heading and the sub both ask for an email address, so they go with the form
            rather than standing over an empty space. */}
        {WAITLIST_ENABLED && (
        <div id="waitlist" className="sec" style={{ padding: '120px 96px 0', textAlign: 'center' }}>
          <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.13em', textTransform: 'uppercase', color: INK3 }}>{t.waitlist.badge}</span>
          <h2 className="dh sec-head" style={{ fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: 52, lineHeight: 1.05, letterSpacing: '-.02em', margin: '24px 0 0' }}>{t.waitlist.head} <em style={{ color: GOLD }}>{t.waitlist.headItalic}</em></h2>
          <p style={{ fontSize: 17, lineHeight: 1.6, color: INK2, maxWidth: 520, margin: '18px auto 34px' }}>{t.waitlist.sub}</p>
          <WaitlistForm t={t.waitlist} privacyLabel={t.legal.privacy} locale={locale} />
          <p style={{ fontSize: 14.5, color: MUTED, margin: '26px 0 0' }}>
            <a className="lnk" href={FOUNDING_URLS[locale]} style={{ fontWeight: 600, color: INK2 }}>{t.waitlist.founding} →</a>
          </p>
        </div>
        )}

      </div>

    </div>
  );
}
