import type { CSSProperties } from 'react';
import { INK, DOT } from './theme';

const round2 = (n: number) => Math.round(n * 100) / 100;

/* ─── Brand marks ("Tegenwicht") — shared by the home and founding pages.
   Moved verbatim from App.tsx; identical markup, no visual change. ───────────── */
export function Mark({ h = 32, stroke = INK, sw = 5 }: { h?: number; stroke?: string; sw?: number }) {
  /* THE BOX IS TIGHT AROUND THE INK ON BOTH AXES, matching the app's `brand-mark.tsx`. The paint
     runs y 9 (23 − 11.5 − 2.5) to y 87.5 (63 + 22 + 2.5) and x 5.5 (30 − 22 − 2.5) to x 54.5, so
     a 49 × 78.5 window on the 60 × 96 grid holds exactly the mark and nothing else.

     THE VERTICAL HALF ARRIVED ON 11 SEPTEMBER, the horizontal half the same evening, and the
     second one was the answer to her controle rather than something anybody could see: the mark's
     box was 60 wide around 49 of ink, so 5,5 units of nothing travelled on each side. Measured
     before it changed, the header's mark began at x 97,37 on a column at x 96 and the footer's at
     97,19. Both are on the column now.

     `h` IS THE ONLY MEASURE A CALLER GIVES. `w` follows from it, because the two used to be spelt
     out side by side and a pair of numbers with nothing comparing them is what this whole round is
     about — four call sites carried a `w` derived by hand, and one of them was already 0,25 off.
     There is deliberately no `w` prop left to override it with. */
  const width = round2((h * 49) / 78.5);
  return (
    <svg width={width} height={h} viewBox="5.5 9 49 78.5" preserveAspectRatio="xMidYMax meet" fill="none" stroke={stroke} strokeWidth={sw} aria-hidden="true">
      <circle cx="30" cy="63" r="22" />
      <circle cx="30" cy="23" r="11.5" />
    </svg>
  );
}
/* The wordmark carries its own face, weight and tracking — the same three the app pins as
   --f-wordmark / --wordmark-weight / --wordmark-tracking. The app is the source and this is a
   hand-kept copy: nothing holds the two together, so when the app's tokens move, this moves too.

   THE WEIGHT IS 600 BECAUSE THAT IS WHAT THE APP RENDERS, whatever its token says: `next/font`
   loads Lora at 600 only, so the product cannot draw 400, while this site ships the variable file
   and could. A true 400 in both means a second Lora weight in the product — the designer's call. */
const WORDMARK_FACE = "'Lora', Georgia, serif";
function Wordmark({ size, color = INK }: { size: number; color?: string }) {
  // `line-height: 1` is hers and load-bearing: without it the span's box is taller than its ink,
  // and a flex row centres the box, which puts the letters high in the header.
  return <span style={{ fontFamily: WORDMARK_FACE, fontSize: size, fontWeight: 600, letterSpacing: '-.02em', lineHeight: 1, color }}>balance<span style={{ color: DOT }}>.</span></span>;
}
/**
 * The mark and the word, as ONE object — the owner's ruling of 11 September 2026.
 *
 * FIVE SURFACES ON THIS SITE draw the logo left and the name right, and measured on the built
 * page they had drifted: the header and the footer sat at a mark 0,85 of the wordmark with a gap
 * of 0,39, while the thanks page and the two share cards sat at 1,19 and 1,15 with gaps of 0,455
 * and 0,40. Nothing compared them, because each site spelled its own three numbers.
 *
 * THE HEADER AND THE FOOTER ARE THE RULE, by the owner's choice, so the page a reader meets first
 * does not move and everything else comes to it: **the mark's ink is 0.85 of the wordmark's size
 * and the gap is 0.45 of it.**
 *
 * THE GAP SAID 0.39 UNTIL HER CONTROLE, and nothing moved when it changed. That 0.39 was measured
 * box-to-box while the mark's box carried 5,5 units of air on each side, so the header has always
 * SHOWN 0,4496 of the wordmark and never 0,39. `Mark` is tight on both axes now, so the gap below
 * is what a reader sees, and the constant was re-based to what the landing already drew.
 *
 * A CALLER GIVES A SIZE AND NOTHING ELSE — no prop for the mark's height, none for the gap. A prop
 * is a second place to put a number, which is how these five came apart.
 *
 * THE APP CARRIES THE SAME TWO CONSTANTS in `frontend/src/components/ui/brand-lockup.tsx`. This
 * site builds separately, with its own theme module and no Tailwind, so it cannot import them;
 * `scripts/check_brand_lockup.py` compares the two files instead, because two copies of a number
 * with nothing between them is exactly what this component was written to end.
 */
/* NOT EXPORTED, and that is the point: nothing in TypeScript reads these two — the component
   below is the only consumer, and `scripts/check_brand_lockup.py` reads them out of the
   SOURCE to compare this file against the other app's copy. An export would be a second way
   in, and a second way in is how the numbers came apart in the first place. */
const LOCKUP_MARK_RATIO = 0.85;
const LOCKUP_GAP_RATIO = 0.45;

export function Lockup({ size, stroke = INK, color = INK, sw = 5, style }: {
  /** The wordmark's font size in px. The mark's height and the gap are derived from it. */
  size: number; stroke?: string; color?: string; sw?: number; style?: CSSProperties;
}) {
  const markH = round2(size * LOCKUP_MARK_RATIO);
  return (
    /* CENTRED. `Wordmark` sets `line-height: 1`, so its box is its em box and its ink sits centred
       in it; `Mark`'s box is its ink. Centring the two boxes therefore centres the two inks. */
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: round2(size * LOCKUP_GAP_RATIO), ...style }}>
      <Mark h={markH} stroke={stroke} sw={sw} />
      <Wordmark size={size} color={color} />
    </span>
  );
}

export function Arrow() {
  return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round"><path d="M7 17L17 7M8 7h9v9" /></svg>;
}
