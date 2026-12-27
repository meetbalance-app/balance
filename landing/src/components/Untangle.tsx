import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import type { CardsCopy, UntangleCopy } from '../copy';
import type { Form } from './UntangleScenes';

/* ─── "Your statement, untangled" (the owner's concept A, 11 October 2026) ────────────────────────
   A bank statement as a bank exports it, and on scroll what Balance does with it, in the order the
   app does it. Each step is something the backend does today, and only that:

   1. A row is filed when Balance is sure (`automatic_filing.py`: the reader's rule, a remembered
      answer, an own-account transfer, or a stage in its measured allowlist); the rest is held.
   2. A bill the recurring detection knows (`recurring_expenses.py`, three bookings or more) has an
      expected day; the ones still to come this month are `bills_due()`.
   3. A held row becomes a question, in the question card's own words (`questions-page.tsx`):
      "Which category for", the name, "Balance doesn't know … yet." — no chips, since it has none.
   4. Two legs of one own-account transfer, same amount within the match window, are a pair and
      count as no spending (`transfer_matcher.py`).
   5. Safe to spend is the payment accounts' balance less the bills still due and the card balances
      due (`safe_to_spend.py`: `safe = buffer - upcoming_bills - card_balances_due`). Budgets are
      not in it, so they are not on the page either.

   THE FIGURE IS THE HERO'S. Each household's closing balance is chosen so the three lines leave the
   hero's example figure, and the section says it is example data.

   THREE FORMS OF THE STORY, AND THE PAGE CARRIES ONE OR TWO. `.ut-stage` is the scroll-driven stage,
   `aria-hidden`, hidden under reduced motion (CSS) and built only when the reader comes near it.
   `.ut-static` is the story without motion: under reduced motion the still pictures (`StillStory`:
   before, after, the number), shown; otherwise the same words and figures as plain lists
   (`ReaderStory`), visually hidden and read by a screen reader. The pictures and the stage live in
   UntangleScenes.tsx, their own chunk, so the first load carries neither: built on load, they cost
   the phone's Lighthouse score two points. The empty `.ut-stage` holds the stage's height until it
   arrives, so nothing shifts. */


export type Fmt = { money: (n: number) => string; money0: (n: number) => string; date: (day: number) => string };
export type Props = Fmt & {
  u: UntangleCopy;
  c: CardsCopy;
  /** The fifth step: the hero's own label, its month already filled in. */
  freeLabel: string;
  /** The hero's example figure, which the three lines leave. */
  total: number;
  account: { name: string; number: string };
  /** The month the example is dated in, the reader's own as the hero's label is: its first day's
      place in a Monday-first week, and its length. */
  month: { firstWeekday: number; days: number };
};


export const signed = (f: Fmt, n: number) => `${n < 0 ? '−' : '+'}${f.money(Math.abs(n))}`;
/** The closing balance: what the three lines under the number need to leave `total`. */
export const closingOf = (u: UntangleCopy, total: number) => total + u.upcoming.reduce((s, b) => s + b.amount, 0) + u.cardsDue;

export function bills_(u: UntangleCopy, f: Fmt) {
  const paid = u.rows.filter((r) => r.recurring).map((r) => ({ day: r.day, cat: r.cat, party: r.party, amount: r.amount, upcoming: false }));
  const due = u.upcoming.map((b) => ({ day: b.day, cat: b.cat, party: b.party, amount: -b.amount, upcoming: true }));
  return [...paid, ...due].sort((a, b) => a.day - b.day).map((b, i) => ({ ...b, i, when: f.date(b.day) }));
}

/* The same story for a screen reader on a page with motion: its words and figures, as plain lists,
   instead of the still story's pictures, which no one there sees. */
function ReaderStory(p: Props) {
  const { u, c, freeLabel, total, account } = p;
  const f: Fmt = p;
  const held = u.rows.find((r) => r.kind === 'held')!;
  const transfer = u.rows.find((r) => r.kind === 'transfer')!;
  const bills = u.upcoming.reduce((s, b) => s + b.amount, 0);
  return (
    <div className="ut-static">
      <h2>{u.head}</h2>
      <p>{u.example}</p>
      <h3>{account.name} {account.number}</h3>
      <ul>{u.rows.map((r, i) => <li key={i}>{f.date(r.day)} {r.text} {signed(f, r.amount)}</li>)}<li>{u.closing} {f.money(closingOf(u, total))}</li></ul>
      <ol>
        <li><h3>{u.steps[0]}</h3><ul>{u.rows.filter((r) => r.cat).map((r, i) => <li key={i}>{r.cat}: {r.party} {signed(f, r.amount)}</li>)}</ul></li>
        <li><h3>{u.steps[1]}</h3><p>{u.earlier}</p><ul>{bills_(u, f).map((b) => <li key={b.i}>{b.when}: {b.cat}, {b.party} {signed(f, b.amount)}</li>)}</ul></li>
        <li><h3>{u.steps[2]}</h3><p>{u.ask.which} {held.party} ({signed(f, held.amount)}, {f.date(held.day)}). {u.ask.unknown.replace('{party}', held.party)} {u.ask.lead}</p></li>
        <li><h3>{u.steps[3]}</h3><p>{c.internalTransfer}: {c.currentAccount} {signed(f, transfer.amount)}, {c.savings} {signed(f, -transfer.amount)}. {c.countedAsSpending}: {f.money(0)}</p></li>
        <li><h3>{freeLabel}</h3><p>{u.buffer} {f.money(closingOf(u, total))}, {u.bills} −{f.money(bills)}, {u.cards} −{f.money(u.cardsDue)}: {f.money0(total)}</p></li>
      </ol>
    </div>
  );
}

const Stage = lazy(() => import('./UntangleScenes').then((m) => ({ default: m.Stage })));
const StillStory = lazy(() => import('./UntangleScenes').then((m) => ({ default: m.StillStory })));

const NARROW = '(max-width: 680px)';
const STILL = '(prefers-reduced-motion: reduce)';

export function Untangle({ make }: { make: () => Props }) {
  /* The form follows the width, and is known on the first client render: the stage sits below the
     fold, so the prerender's wide form being swapped for the narrow one moves nothing a reader sees. */
  const [form, setForm] = useState<Form>(() => (typeof window !== 'undefined' && window.matchMedia?.(NARROW).matches ? 'narrow' : 'wide'));
  useEffect(() => {
    const mq = window.matchMedia(NARROW);
    const on = () => setForm(mq.matches ? 'narrow' : 'wide');
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  /* THE STAGE IS BUILT WHEN THE READER COMES NEAR IT, never on load, and never under reduced motion. */
  const [still] = useState(() => typeof window !== 'undefined' && !!window.matchMedia?.(STILL).matches);
  /* THE WORDS COME ONE TASK AFTER THE PAGE (Lighthouse, mobile): built in the page's first render
     they lengthened its one long task by ~70ms of blocking time; built in a task of their own they
     add none. They are visually hidden there, or below the fold under reduced motion, so their
     arrival moves nothing a reader sees; the prerender, which waits, captures them. */
  const [p, setP] = useState<Props | null>(null);
  useEffect(() => {
    const id = setTimeout(() => setP(make()), 0);
    return () => clearTimeout(id);
  }, [make]);
  const [near, setNear] = useState(false);
  const holder = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Never under the build's prerender either: the captured page keeps the light holder.
    if (near || !holder.current || window.matchMedia(STILL).matches || (window as { __PRERENDER__?: boolean }).__PRERENDER__) return;
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) setNear(true); }, { rootMargin: '0px' });
    io.observe(holder.current);
    return () => io.disconnect();
  }, [near]);
  return (
    <section id="untangled" className="ut sec" style={{ padding: '72px 96px 0' }}>
      {near && p
        ? <Suspense fallback={<div className="ut-stage" aria-hidden="true" />}><Stage key={form} {...p} form={form} /></Suspense>
        : <div className="ut-stage" ref={holder} aria-hidden="true" />}
      {p && (still ? <Suspense fallback={<ReaderStory {...p} />}><StillStory {...p} /></Suspense> : <ReaderStory {...p} />)}
    </section>
  );
}
