import { useEffect, useRef, type CSSProperties, type ReactNode } from 'react';
import type { CardsCopy, StatementRow, UntangleCopy } from '../copy';
import { INK, INK2, INK3, SURFACE, TINT, SAGE, GREEN, TEAL, CLAY, OCHRE, MAUVE, BORDER, BORDER_STRONG, SOFT, GOLD, DRAFT_INK, SERIF_DISPLAY } from '../theme';
import { Pill } from './Shared';
import { bills_, closingOf, signed, type Fmt, type Props } from './Untangle';

/* The pictures of "Your statement, untangled" (Untangle.tsx says what the story is and what each
   step rests on): the scroll-driven stage and the still story. Their own chunk, loaded only when a
   reader needs one — the stage when the section comes near, the still story under reduced motion —
   so the page's first load carries neither. */

const MONO = "ui-monospace, 'SFMono-Regular', Menlo, Consolas, 'Liberation Mono', monospace";
/* One hue per category, the landing's accents; the words beside each dot carry the meaning. */
const HUES = [TEAL, SAGE, OCHRE, CLAY, MAUVE, GREEN, OCHRE, TEAL, SAGE];

/* ─── Pieces, shared by the stage and the still story ────────────────────────────────────────── */

function StatementPanel({ u, account, f, rows, total, live }: { u: UntangleCopy; account: Props['account']; f: Fmt; rows: StatementRow[]; total: number; live?: boolean }) {
  return (
    <div style={{ background: SURFACE, border: `1px solid ${BORDER}`, borderRadius: 16, padding: '14px 18px 10px', boxShadow: '0 12px 32px rgba(40,36,28,.07)' }}>
      <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 12, paddingBottom: 10, borderBottom: `1px solid ${BORDER}` }}>
        <span style={{ fontWeight: 600, fontSize: 14, color: INK }}>{account.name}</span>
        <span style={{ fontFamily: MONO, fontSize: 11, color: INK3, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{account.number}</span>
      </div>
      {rows.map((r, i) => (
        <div key={i} data-ut-row={live ? i : undefined} className="ut-row" style={{ position: 'relative', display: 'grid', gridTemplateColumns: '56px 1fr auto', gap: 8, alignItems: 'start', padding: '7px 0', borderBottom: '1px solid rgba(40,36,28,.06)', fontFamily: MONO, fontSize: 11, lineHeight: '15px' }}>
          <span style={{ color: INK3, whiteSpace: 'nowrap' }}>{f.date(r.day)}</span>
          <span className={live ? 'ut-desc ut-clamp' : 'ut-desc'} style={{ color: INK2, overflowWrap: 'anywhere' }}>{r.text}</span>
          <span style={{ color: r.amount > 0 ? SAGE : INK, fontSize: 12, whiteSpace: 'nowrap' }}>{signed(f, r.amount)}</span>
          {live && (r.kind === 'held' || r.kind === 'transfer') && (
            <span data-ut-mark={i} style={{ position: 'absolute', inset: '2px -8px', border: `1.5px dashed ${r.kind === 'held' ? MAUVE : OCHRE}`, borderRadius: 8, opacity: 0, pointerEvents: 'none' }} />
          )}
        </div>
      ))}
      <div data-ut-closing={live ? '' : undefined} style={{ display: 'flex', justifyContent: 'space-between', padding: '9px 0 2px', fontSize: 12.5, fontWeight: 600, color: INK }}>
        <span>{u.closing}</span><span style={{ fontFamily: MONO }}>{f.money(closingOf(u, total))}</span>
      </div>
    </div>
  );
}


function Chip({ cat, party, amount, when, hue, dashed, f, width }: { cat?: string; party: string; amount: number; when: string; hue: string; dashed?: boolean; f: Fmt; width?: number }) {
  return (
    <div style={{ width, boxSizing: 'border-box', display: 'flex', alignItems: 'center', gap: 10, padding: '8px 12px', background: dashed ? TINT : SURFACE, border: dashed ? `1.5px dashed ${BORDER_STRONG}` : `1px solid ${BORDER}`, borderRadius: 12, boxShadow: dashed ? 'none' : '0 4px 14px rgba(40,36,28,.06)' }}>
      <span style={{ width: 8, height: 8, flex: 'none', borderRadius: '50%', background: cat ? hue : 'transparent', border: cat ? 'none' : `1.5px dashed ${INK3}` }} />
      <span style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 1 }}>
        <span style={{ fontSize: 11.5, fontWeight: 600, color: INK2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{cat ?? '—'}</span>
        <span style={{ fontSize: 13.5, color: INK, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{party}</span>
      </span>
      <span style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 1, flex: 'none' }}>
        <span style={{ fontSize: 13.5, fontWeight: 500, color: amount > 0 ? SAGE : INK, fontVariantNumeric: 'tabular-nums' }}>{signed(f, amount)}</span>
        <span style={{ fontSize: 11, color: INK3 }}>{when}</span>
      </span>
    </div>
  );
}

function Calendar({ month, marks, live }: { month: Props['month']; marks: { day: number; upcoming: boolean; i: number }[]; live?: boolean }) {
  const cells: ReactNode[] = [];
  for (let k = 0; k < month.firstWeekday; k++) cells.push(<span key={`b${k}`} />);
  for (let d = 1; d <= month.days; d++) {
    const m = marks.find((x) => x.day === d);
    cells.push(
      <span key={d} style={{ position: 'relative', display: 'flex', alignItems: 'center', justifyContent: 'center', height: 30, fontSize: 11.5, color: m ? INK : INK3, fontVariantNumeric: 'tabular-nums' }}>
        {m && (
          <span data-ut-cell={live ? m.i : undefined} style={{ position: 'absolute', inset: 3, borderRadius: 8, background: m.upcoming ? 'transparent' : SOFT, border: m.upcoming ? `1.5px dashed ${OCHRE}` : `1.5px solid ${SAGE}` }} />
        )}
        <span style={{ position: 'relative', fontWeight: m ? 600 : 400 }}>{d}</span>
      </span>,
    );
  }
  return <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', gap: 2 }}>{cells}</div>;
}

function QuestionCard({ u, row, f }: { u: UntangleCopy; row: StatementRow; f: Fmt }) {
  return (
    <div style={{ background: SURFACE, border: `1px solid ${BORDER}`, borderRadius: 20, padding: '24px 26px 20px', boxShadow: '0 16px 40px rgba(40,36,28,.10)', display: 'flex', flexDirection: 'column', gap: 8 }}>
      <span style={{ fontSize: 13, color: INK2 }}>{u.ask.which}</span>
      <span style={{ fontFamily: SERIF_DISPLAY, fontSize: 30, lineHeight: 1.15, color: INK }}>{row.party}</span>
      <span style={{ fontSize: 13, color: INK3, fontVariantNumeric: 'tabular-nums' }}>{signed(f, row.amount)} · {f.date(row.day)}</span>
      <span style={{ fontSize: 13, color: INK2, marginTop: 6 }}>{u.ask.unknown.replace('{party}', row.party)}</span>
      <span style={{ marginTop: 4, padding: '9px 12px', border: `1px solid ${BORDER}`, borderRadius: 10, fontSize: 13, color: INK3 }}>{u.ask.search}</span>
      <span style={{ fontSize: 12.5, color: INK3 }}>{u.ask.lead}</span>
      <span style={{ alignSelf: 'flex-end', marginTop: 4, fontSize: 13, color: INK2, borderBottom: `1px solid ${BORDER_STRONG}` }}>{u.ask.dontKnow}</span>
    </div>
  );
}

function TransferPanel({ u, c, row, f, live }: { u: UntangleCopy; c: CardsCopy; row: StatementRow; f: Fmt; live?: boolean }) {
  const legs = [
    { name: c.currentAccount, text: row.text, amount: row.amount },
    { name: c.savings, text: u.savingsLeg, amount: -row.amount },
  ];
  return (
    <div style={{ background: SURFACE, border: `1px solid ${BORDER}`, borderRadius: 20, padding: '20px 24px', boxShadow: '0 16px 40px rgba(40,36,28,.10)' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 8 }}>
        <span style={{ fontWeight: 600, fontSize: 15 }}>{c.internalTransfer}</span>
        <span style={{ fontSize: 12.5, fontWeight: 600, color: '#7a5f30', background: '#f3ede4', padding: '4px 10px', borderRadius: 999 }}>{c.matchedPair}</span>
      </div>
      {legs.map((l, i) => (
        <div key={i} data-ut-leg={live ? i : undefined} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 0', borderTop: '1px solid rgba(40,36,28,.06)' }}>
          <span style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 2 }}>
            <span style={{ fontWeight: 500, fontSize: 14 }}>{l.name}</span>
            <span style={{ fontFamily: MONO, fontSize: 10.5, color: INK3, overflowWrap: 'anywhere' }}>{l.text}</span>
          </span>
          <span style={{ position: 'relative', fontWeight: 500, fontSize: 14, color: l.amount > 0 ? SAGE : INK, whiteSpace: 'nowrap' }}>
            {signed(f, l.amount)}
            <span data-ut-strike={live ? i : undefined} style={{ position: 'absolute', left: -2, right: -2, top: '50%', height: 1.5, background: INK2, transformOrigin: 'left center', transform: live ? 'scaleX(0)' : undefined }} />
          </span>
        </div>
      ))}
      <div data-ut-zero={live ? '' : undefined} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', background: '#ebefea', borderRadius: 12, padding: '12px 16px', marginTop: 10 }}>
        <span style={{ fontSize: 12.5, color: INK2 }}>{c.countedAsSpending}</span>
        <span style={{ fontWeight: 700, fontSize: 16 }}>{f.money(0)}</span>
      </div>
    </div>
  );
}

function Equation({ u, f, freeLabel, total, live, label = true }: { u: UntangleCopy; f: Fmt; freeLabel: string; total: number; live?: boolean; label?: boolean }) {
  const bills = u.upcoming.reduce((s, b) => s + b.amount, 0);
  const lines = [
    { label: u.buffer, value: f.money(closingOf(u, total)) },
    { label: u.bills, value: `−${f.money(bills)}` },
    { label: u.cards, value: `−${f.money(u.cardsDue)}` },
  ];
  return (
    <div style={{ background: SURFACE, border: `1px solid ${BORDER}`, borderRadius: 20, padding: '22px 26px 24px', boxShadow: '0 16px 40px rgba(40,36,28,.10)' }}>
      {lines.map((l, i) => (
        <div key={i} data-ut-line={live ? i : undefined} style={{ display: 'flex', justifyContent: 'space-between', gap: 14, padding: '9px 0', borderBottom: `1px solid ${BORDER}`, fontSize: 14, color: INK2 }}>
          <span>{l.label}</span><span style={{ color: INK, fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>{l.value}</span>
        </div>
      ))}
      <div data-ut-total={live ? '' : undefined} style={{ marginTop: 16, display: 'flex', flexDirection: 'column', gap: 8 }}>
        {label && <span style={{ fontSize: 10.5, fontWeight: 600, letterSpacing: '.11em', textTransform: 'uppercase', color: INK3 }}>{freeLabel}</span>}
        <span data-ut-figure={live ? '' : undefined} style={{ fontFamily: SERIF_DISPLAY, fontSize: 52, fontWeight: 500, lineHeight: 1, letterSpacing: '-.015em', color: INK, fontVariantNumeric: 'tabular-nums' }}>{f.money0(total)}</span>
        <span data-ut-underline={live ? '' : undefined} style={{ display: 'block', width: 120, height: 2, background: GOLD, transformOrigin: 'left center' }} />
      </div>
    </div>
  );
}


/* ─── The still story: before, after, the number ─────────────────────────────────────────────── */

export function StillStory(p: Props) {
  const { u, c, freeLabel, total, account, month } = p;
  const f: Fmt = p;
  const filed = u.rows.filter((r) => r.cat);
  const held = u.rows.find((r) => r.kind === 'held')!;
  const transfer = u.rows.find((r) => r.kind === 'transfer')!;
  const b = bills_(u, f);
  const step = (label: string, body: ReactNode, n: number, note?: string) => (
    <li className="ut-still-step" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <h3 style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: 24, lineHeight: 1.2, color: INK }}><span style={{ color: GOLD }}>{n}.</span> {label}</h3>
      {note && <p style={{ margin: '-6px 0 0', fontSize: 13.5, color: INK3 }}>{note}</p>}
      {body}
    </li>
  );
  return (
    <div className="ut-static">
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 16 }}>
        <Pill>{u.example}</Pill>
        <h2 className="dh sec-head" style={{ margin: 0, fontFamily: SERIF_DISPLAY, fontWeight: 400, fontSize: 52, lineHeight: 1.05, letterSpacing: '-.02em', color: INK }}>{u.head}</h2>
      </div>
      <div className="ut-still-grid">
        <div><StatementPanel u={u} account={account} f={f} rows={u.rows} total={total} /></div>
        <ol style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 36 }}>
          {step(u.steps[0], <div className="ut-still-chips">{filed.map((r, i) => <Chip key={i} cat={r.cat} party={r.party} amount={r.amount} when={f.date(r.day)} hue={HUES[i % HUES.length]} f={f} />)}</div>, 1)}
          {step(u.steps[1], (
            <div className="ut-still-bills">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>{b.map((x) => <Chip key={x.i} cat={x.cat} party={x.party} amount={x.amount} when={x.when} hue={x.upcoming ? OCHRE : SAGE} dashed={x.upcoming} f={f} />)}</div>
              <div aria-hidden="true"><Calendar month={month} marks={b.map((x) => ({ day: x.day, upcoming: x.upcoming, i: x.i }))} /></div>
            </div>
          ), 2, u.earlier)}
          {step(u.steps[2], <QuestionCard u={u} row={held} f={f} />, 3)}
          {step(u.steps[3], <TransferPanel u={u} c={c} row={transfer} f={f} />, 4)}
          {step(freeLabel, <Equation u={u} f={f} freeLabel={freeLabel} total={total} label={false} />, 5)}
        </ol>
      </div>
    </div>
  );
}

/* The same story for a screen reader on a page with motion: its words and figures, as plain lists.
   Built instead of the still story's pictures, which no one there sees: those cost the phone ~150ms

/* ─── The stage: one canvas per form, art-directed, scaled to the column ─────────────────────── */

/** The design canvas of each form. Every position below is in its pixels; the canvas is scaled to
 *  fit the column and the screen, so the choreography is the same at any size of that form. */
const FORMS = {
  wide: { W: 1120, H: 640, stmt: { x: 0, y: 112, w: 500, start: 310 }, zone: { x: 560, y: 196, w: 560 }, chipW: 268 },
  narrow: { W: 346, H: 640, stmt: { x: 0, y: 150, w: 346, start: 0 }, zone: { x: 0, y: 150, w: 346 }, chipW: 346 },
};
export type Form = keyof typeof FORMS;

/* Where each step sits on the scroll, from 0 (the section's top at the header) to 1 (its end). */
const T = { cat: [0.06, 0.26], rec: [0.26, 0.44], ask: [0.44, 0.6], tr: [0.6, 0.76], num: [0.76, 0.92] } as const;
const STEP_STARTS = [T.cat[0], T.rec[0], T.ask[0], T.tr[0], T.num[0], 1.01];

/** The sticky header's height (`Header` in Shared.tsx); `.ut-sticky` stands under it. */
const HEADER = 66;
const clamp01 = (x: number) => (x < 0 ? 0 : x > 1 ? 1 : x);
const ease = (x: number) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
const seg = (p: number, a: number, b: number) => ease(clamp01((p - a) / (b - a)));
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

export function Stage(p: Props & { form: Form }) {
  const { u, c, freeLabel, total, account, month, form } = p;
  const f: Fmt = p;
  const F = FORMS[form];
  const wide = form === 'wide';
  const sectionRef = useRef<HTMLDivElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLDivElement>(null);
  const filed = u.rows.map((r, i) => ({ r, i })).filter((x) => x.r.cat);
  const heldIdx = u.rows.findIndex((r) => r.kind === 'held');
  const trIdx = u.rows.findIndex((r) => r.kind === 'transfer');
  const b = bills_(u, f);
  const billsTotal = u.upcoming.reduce((s, x) => s + x.amount, 0);
  const closing = closingOf(u, total);

  /* The chips: every filed row, and on the phone the two the statement leaves for later, so the
     list stands where the statement stood. */
  const chips = [
    ...filed.map(({ r, i }, j) => ({ key: `f${i}`, row: i, j, cat: r.cat, party: r.party, amount: r.amount, when: f.date(r.day), hue: HUES[j % HUES.length], dashed: false, bill: b.find((x) => !x.upcoming && x.day === r.day && x.party === r.party)?.i ?? -1, pending: false })),
    ...(wide ? [] : [heldIdx, trIdx].map((i, k) => ({ key: `p${i}`, row: i, j: filed.length + k, cat: undefined, party: u.rows[i].party, amount: u.rows[i].amount, when: f.date(u.rows[i].day), hue: INK3, dashed: true, bill: -1, pending: true }))),
  ];
  const upcoming = b.filter((x) => x.upcoming);
  const listPos = (j: number) => (wide ? { x: F.zone.x + (j % 2) * (F.chipW + 24), y: F.zone.y + Math.floor(j / 2) * 66 } : { x: 0, y: F.zone.y + j * 52 });
  const billPos = (i: number) => ({ x: F.zone.x, y: F.zone.y + i * (wide ? 64 : 52) });
  const calPos = wide ? { x: F.zone.x + F.chipW + 24, y: F.zone.y, w: F.zone.w - F.chipW - 24 } : { x: 0, y: F.zone.y + b.length * 52 + 14, w: F.W };
  const cardPos = { x: F.zone.x, y: F.zone.y + (wide ? 0 : 40), w: wide ? F.zone.w : F.W };

  useEffect(() => {
    const section = sectionRef.current, wrap = wrapRef.current, canvas = canvasRef.current;
    if (!section || !wrap || !canvas) return;
    const one = (sel: string) => canvas.querySelector<HTMLElement>(sel);
    const all = (sel: string) => Array.from(canvas.querySelectorAll<HTMLElement>(sel));
    const put = (el: HTMLElement | null, x: number, y: number, o: number, s = 1) => {
      if (!el) return;
      el.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) scale(${s.toFixed(3)})`;
      el.style.opacity = o.toFixed(3);
      el.style.visibility = o < 0.005 ? 'hidden' : 'visible';
    };
    const stmt = one('[data-ut-stmt]');
    const rows = all('[data-ut-row]');
    const marks = new Map(all('[data-ut-mark]').map((el) => [Number(el.dataset.utMark), el]));
    const chipEls = all('[data-ut-chip]');
    const upEls = all('[data-ut-up]');
    const cal = one('[data-ut-cal]');
    const cells = new Map(all('[data-ut-cell]').map((el) => [Number(el.dataset.utCell), el]));
    const ask = one('[data-ut-ask]');
    const tr = one('[data-ut-tr]');
    const legs = all('[data-ut-leg]');
    const strikes = all('[data-ut-strike]');
    const zero = one('[data-ut-zero]');
    const eq = one('[data-ut-eq]');
    const lines = all('[data-ut-line]');
    const totalEl = one('[data-ut-total]');
    const figure = one('[data-ut-figure]');
    const underline = one('[data-ut-underline]');
    const closingEl = one('[data-ut-closing]');
    const labels = all('[data-ut-label]');
    const dots = all('[data-ut-dot]');
    const note = one('[data-ut-note]');

    // Where each row and the closing line stand in the canvas: measured, since a row takes one line or two.
    const rowAt = (i: number) => F.stmt.y + (rows[i]?.offsetTop ?? 0);
    const closingAt = F.stmt.y + (closingEl?.offsetTop ?? 0);
    let scale = 1, shownFigure = '';
    const fit = () => {
      scale = Math.min(wrap.clientWidth / F.W, wrap.clientHeight / F.H);
      const left = (wrap.clientWidth - F.W * scale) / 2, top = Math.max(0, (wrap.clientHeight - F.H * scale) / 2);
      canvas.style.transform = `translate(${left.toFixed(1)}px, ${top.toFixed(1)}px) scale(${scale.toFixed(4)})`;
    };

    const draw = (pr: number) => {
      // The statement: alone in the middle at first on the wide form, then aside.
      const aside = wide ? seg(pr, T.cat[0] - 0.03, T.cat[0] + 0.05) : 0;
      const sx = lerp(F.stmt.start, F.stmt.x, aside);
      const gone = wide ? seg(pr, T.num[1], 0.985) : seg(pr, T.cat[0] + 0.06, T.cat[0] + 0.16);
      put(stmt, sx, F.stmt.y, 1 - gone);
      const numIn = seg(pr, T.num[0], T.num[0] + 0.04);
      if (closingEl) closingEl.style.background = `rgba(138,110,56,${(0.14 * numIn * (1 - gone)).toFixed(3)})`;

      chipEls.forEach((el, k) => {
        const ch = chips[k];
        const a = T.cat[0] + ch.j * 0.018, t1 = seg(pr, a, a + 0.07);
        const from = { x: sx + (wide ? F.stmt.w - F.chipW : 0), y: rowAt(ch.row) - (wide ? 6 : 0) };
        const to = listPos(ch.j);
        let x = lerp(from.x, to.x, t1), y = lerp(from.y, to.y, t1);
        let o = wide ? clamp01(t1 * 3) : t1;
        if (ch.bill >= 0) {
          const ra = T.rec[0] + ch.bill * 0.02, t2 = seg(pr, ra, ra + 0.07);
          const bp = billPos(ch.bill);
          x = lerp(x, bp.x, t2); y = lerp(y, bp.y, t2);
        } else {
          o *= 1 - seg(pr, T.rec[0], T.rec[0] + 0.05);
        }
        o *= 1 - seg(pr, T.ask[0], T.ask[0] + 0.04);
        put(el, x, y, o);
        // The row it came from steps back as it is filed.
        if (wide && !ch.pending) { const r = rows[ch.row]; if (r) r.style.opacity = (1 - 0.45 * t1).toFixed(3); }
      });

      upEls.forEach((el, k) => {
        const bi = upcoming[k].i, a = T.rec[0] + 0.06 + k * 0.025, t = seg(pr, a, a + 0.06);
        const bp = billPos(bi);
        put(el, bp.x + 24 * (1 - t), bp.y, t * (1 - seg(pr, T.ask[0], T.ask[0] + 0.04)));
      });
      put(cal, calPos.x, calPos.y, seg(pr, T.rec[0], T.rec[0] + 0.06) * (1 - seg(pr, T.ask[0], T.ask[0] + 0.04)));
      cells.forEach((el, i) => {
        const x = b[i];
        const a = x.upcoming ? T.rec[0] + 0.06 + upcoming.indexOf(x) * 0.025 : T.rec[0] + i * 0.02;
        el.style.opacity = seg(pr, a + 0.03, a + 0.08).toFixed(3);
      });

      // The question: out of the row it is about.
      const t3 = seg(pr, T.ask[0] + 0.02, T.ask[0] + 0.1);
      const askFrom = wide ? { x: sx, y: rowAt(heldIdx) - 20, s: 0.6 } : { ...listPos(filed.length), s: 0.85 };
      put(ask, lerp(askFrom.x, cardPos.x, t3), lerp(askFrom.y, cardPos.y, t3), t3 * (1 - seg(pr, T.tr[0], T.tr[0] + 0.04)), lerp(askFrom.s, 1, t3));
      const markHeld = marks.get(heldIdx), markTr = marks.get(trIdx);
      if (markHeld) markHeld.style.opacity = (seg(pr, T.cat[1] - 0.04, T.cat[1]) * (1 - seg(pr, T.tr[0], T.tr[0] + 0.04))).toFixed(3);
      if (rows[heldIdx]) rows[heldIdx].style.opacity = (1 - 0.45 * seg(pr, T.ask[0] + 0.1, T.ask[0] + 0.14)).toFixed(3);

      // The transfer: its row, and the savings account's leg arriving to meet it.
      const t4 = seg(pr, T.tr[0] + 0.02, T.tr[0] + 0.1);
      const trFrom = wide ? { x: sx, y: rowAt(trIdx) - 20, s: 0.6 } : { ...listPos(filed.length + 1), s: 0.85 };
      put(tr, lerp(trFrom.x, cardPos.x, t4), lerp(trFrom.y, cardPos.y, t4), t4 * (1 - seg(pr, T.num[0], T.num[0] + 0.04)), lerp(trFrom.s, 1, t4));
      const leg2 = seg(pr, T.tr[0] + 0.07, T.tr[0] + 0.12);
      if (legs[1]) { legs[1].style.transform = `translateX(${(60 * (1 - leg2)).toFixed(1)}px)`; legs[1].style.opacity = leg2.toFixed(3); }
      const cancel = seg(pr, T.tr[0] + 0.11, T.tr[0] + 0.15);
      strikes.forEach((el) => { el.style.transform = `scaleX(${cancel.toFixed(3)})`; });
      if (zero) zero.style.opacity = cancel.toFixed(3);
      if (markTr) markTr.style.opacity = (seg(pr, T.cat[1] - 0.04, T.cat[1]) * (1 - seg(pr, T.num[0], T.num[0] + 0.04))).toFixed(3);
      if (rows[trIdx]) rows[trIdx].style.opacity = (1 - 0.45 * t4).toFixed(3);

      // The number: the balance arrives, the bills and the cards leave it, the figure stays.
      const eqX = wide ? lerp(F.zone.x, (F.W - F.zone.w) / 2, seg(pr, T.num[1], 0.985)) : cardPos.x;
      put(eq, eqX, cardPos.y, seg(pr, T.num[0] + 0.01, T.num[0] + 0.05));
      const l = [0, 1, 2].map((k) => seg(pr, T.num[0] + 0.02 + k * 0.035, T.num[0] + 0.07 + k * 0.035));
      lines.forEach((el, k) => {
        const fromY = k === 0 && wide ? (closingAt - cardPos.y) * (1 - l[0]) : 16 * (1 - l[k]);
        const fromX = k === 0 && wide ? (sx - eqX) * (1 - l[0]) : 0;
        el.style.transform = `translate(${fromX.toFixed(1)}px, ${fromY.toFixed(1)}px)`;
        el.style.opacity = l[k].toFixed(3);
      });
      if (totalEl) totalEl.style.opacity = l[0].toFixed(3);
      const now = closing - billsTotal * l[1] - u.cardsDue * l[2];
      const text = f.money0(now);
      if (figure && text !== shownFigure) { figure.textContent = text; shownFigure = text; }
      const peak = seg(pr, T.num[0] + 0.12, T.num[1]);
      if (figure) figure.style.color = peak > 0.5 ? INK : INK2;
      if (underline) underline.style.transform = `scaleX(${peak.toFixed(3)})`;

      // The step's words, and where the reader is among the five.
      const shift = wide ? eqX - F.zone.x : 0;
      labels.forEach((el, k) => {
        const o = seg(pr, STEP_STARTS[k] - 0.01, STEP_STARTS[k] + 0.03) * (1 - seg(pr, STEP_STARTS[k + 1] - 0.02, STEP_STARTS[k + 1] + 0.01));
        el.style.opacity = o.toFixed(3);
        el.style.visibility = o < 0.005 ? 'hidden' : 'visible';
        el.style.transform = `translate(${shift.toFixed(1)}px, ${(10 * (1 - o)).toFixed(1)}px)`;
      });
      if (note) { note.style.opacity = labels[1]?.style.opacity ?? '0'; note.style.visibility = labels[1]?.style.visibility ?? 'hidden'; note.style.transform = labels[1]?.style.transform ?? ''; }
      const at = STEP_STARTS.findIndex((s) => pr < s) - 1;
      dots.forEach((el, k) => { el.style.background = k <= at ? GOLD : BORDER_STRONG; });
    };

    let frame = 0, visible = false;
    const tick = () => {
      frame = 0;
      // 0 when the section's top meets the sticky header, 1 when its sticky frame lets go.
      const rect = section.getBoundingClientRect();
      const run = rect.height - (window.innerHeight - HEADER);
      draw(clamp01((HEADER - rect.top) / Math.max(1, run)));
    };
    const ask_ = () => { if (visible && !frame) frame = requestAnimationFrame(tick); };
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; ask_(); });
    io.observe(section);
    const onResize = () => { fit(); ask_(); };
    fit();
    draw(0);
    window.addEventListener('scroll', ask_, { passive: true });
    window.addEventListener('resize', onResize);
    return () => {
      io.disconnect();
      window.removeEventListener('scroll', ask_);
      window.removeEventListener('resize', onResize);
      if (frame) cancelAnimationFrame(frame);
    };
  }, [form]);

  const abs: CSSProperties = { position: 'absolute', left: 0, top: 0, transformOrigin: '0 0', willChange: 'transform, opacity' };
  const hidden: CSSProperties = { ...abs, opacity: 0, visibility: 'hidden' };
  return (
    <div className="ut-stage" ref={sectionRef} aria-hidden="true">
      <div className="ut-sticky">
        <div className="ut-wrap" ref={wrapRef}>
          <div ref={canvasRef} style={{ position: 'absolute', left: 0, top: 0, width: F.W, height: F.H, transformOrigin: '0 0' }}>
            <div style={{ ...abs, display: 'flex', alignItems: 'center', gap: 14 }}>
              <Pill>{u.example}</Pill>
              <span style={{ display: 'flex', gap: 6 }}>{[0, 1, 2, 3, 4].map((k) => <span key={k} data-ut-dot style={{ width: 7, height: 7, borderRadius: '50%', background: BORDER_STRONG }} />)}</span>
            </div>
            <div style={{ ...abs, top: 34, width: F.W, fontFamily: SERIF_DISPLAY, fontSize: wide ? 46 : 26, lineHeight: 1.05, letterSpacing: '-.02em', color: INK }}>{u.head}</div>
            {[...u.steps, freeLabel].map((s, k) => (
              <div key={k} data-ut-label style={{ ...hidden, left: wide ? F.zone.x : 0, top: wide ? 116 : 76, width: wide ? F.zone.w : F.W, fontFamily: SERIF_DISPLAY, fontStyle: 'italic', fontSize: wide ? 28 : 19, lineHeight: 1.2, color: DRAFT_INK }}>{s}</div>
            ))}
            <div data-ut-note style={{ ...hidden, left: wide ? F.zone.x : 0, top: wide ? 158 : 128, fontSize: 13, color: INK3 }}>{u.earlier}</div>
            <div data-ut-stmt style={{ ...abs, width: F.stmt.w, transform: `translate3d(${F.stmt.start}px, ${F.stmt.y}px, 0)` }}>
              <StatementPanel u={u} account={account} f={f} rows={u.rows} total={total} live />
            </div>
            <div data-ut-cal style={{ ...hidden, width: calPos.w }}>
              <Calendar month={month} marks={b.map((x) => ({ day: x.day, upcoming: x.upcoming, i: x.i }))} live />
            </div>
            {chips.map((ch) => (
              <div key={ch.key} data-ut-chip style={hidden}>
                <Chip cat={ch.cat} party={ch.party} amount={ch.amount} when={ch.when} hue={ch.hue} dashed={ch.dashed} f={f} width={F.chipW} />
              </div>
            ))}
            {upcoming.map((x) => (
              <div key={x.i} data-ut-up style={hidden}>
                <Chip cat={x.cat} party={x.party} amount={x.amount} when={x.when} hue={OCHRE} dashed f={f} width={F.chipW} />
              </div>
            ))}
            <div data-ut-ask style={{ ...hidden, width: cardPos.w }}><QuestionCard u={u} row={u.rows[heldIdx]} f={f} /></div>
            <div data-ut-tr style={{ ...hidden, width: cardPos.w }}><TransferPanel u={u} c={c} row={u.rows[trIdx]} f={f} live /></div>
            <div data-ut-eq style={{ ...hidden, width: cardPos.w }}><Equation u={u} f={f} freeLabel={freeLabel} total={total} live /></div>
          </div>
        </div>
      </div>
    </div>
  );
}
