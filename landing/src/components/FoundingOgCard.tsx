import type { Copy, FoundingCopy } from '../copy';
import { Lockup } from '../Brand';
import { INK, INK2, MUTED, BG, SURFACE, SAGE, BORDER, SERIF } from '../theme';

/* Founding share card (1200×630) — rendered at /founding[/nl|/de]/?og and
   screenshotted by scripts/gen-og-image.mjs into public/og-founding-<locale>.png.
   Built from the same tokens as the page so the card can't drift from the design. */
const BARS = [
  { h: 150, c: BORDER }, { h: 222, c: '#ddd4c5' }, { h: 128, c: '#ebe9e1' },
  { h: 262, c: BORDER }, { h: 360, c: SAGE }, { h: 198, c: '#ddd4c5' },
];

export function FoundingOgCard({ copy }: { copy: Copy }) {
  const t = (copy.founding ?? {}) as FoundingCopy;
  return (
    <div className="og-card" style={{ position: 'relative', width: 1200, height: 630, overflow: 'hidden', background: BG, color: INK, fontFamily: "'Hanken Grotesk', sans-serif" }}>
      <div style={{ position: 'absolute', right: 72, bottom: 0, display: 'flex', alignItems: 'flex-end', gap: 18 }}>
        {BARS.map((b, i) => <div key={i} style={{ width: 46, height: b.h, borderRadius: 23, background: b.c }} />)}
      </div>
      <div style={{ position: 'absolute', top: 60, left: 64, display: 'flex' }}><Lockup size={30} /></div>
      <div style={{ position: 'absolute', top: 62, right: 64, display: 'inline-flex', alignItems: 'center', gap: 10, background: SURFACE, border: `1px solid rgba(40,36,28,.07)`, borderRadius: 999, padding: '9px 17px', fontSize: 18, fontWeight: 600, color: INK2 }}>
        <span style={{ width: 9, height: 9, borderRadius: '50%', background: SAGE }} />Founding
      </div>
      {/* Balanced like the page's head (the designer, 5 October 2026, #2129), so no word of it stands
          alone on a line; the copy's no-break space keeps Balance Cloud whole. */}
      <h1 style={{ position: 'absolute', left: 64, top: 176, margin: 0, maxWidth: 700, fontFamily: SERIF, fontWeight: 400, fontSize: 78, lineHeight: 1.0, letterSpacing: '-.015em', color: INK, textWrap: 'balance' }}>{t.hero?.head} {t.hero?.headItalic}</h1>
      {/* The dash keeps the word before it (#1858): the English tagline wrapped as "… and Canada" /
          "— self-hosted …", a line opening with a dash. A no-break space, here and not in the copy,
          which the core-sentence gate holds word for word to the dictionary. */}
      {/* A subline over 150 characters takes four lines at 25px and runs into the address line under
          it (the German tagline, 153, by 21px; 1 October 2026), so it is set at 22px and takes three.
          The rule is the length, not the language; the designer has been asked for her own fit. */}
      <p style={{ position: 'absolute', left: 66, top: 430, margin: 0, maxWidth: 620, fontSize: (t.hero?.sub?.length ?? 0) > 150 ? 22 : 25, lineHeight: 1.4, color: INK2 }}>{t.hero?.sub?.replace(/ —/g, ' —')}</p>
      <div style={{ position: 'absolute', left: 66, bottom: 48, fontSize: 22, fontWeight: 500, color: MUTED }}>meetbalance.app/founding</div>
    </div>
  );
}
