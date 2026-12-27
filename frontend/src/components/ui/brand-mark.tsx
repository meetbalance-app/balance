/**
 * The Balance brand mark ("Tegenwicht") — two circles in balance. Stroke-only: the big circle
 * inherits the surrounding text colour (`currentColor`), and the small one, the counterweight,
 * carries the brand dot's tan in both themes, as the app icon does in gold. Size it with a
 * height class; the width follows the aspect ratio automatically.
 *
 * Brand colours: ink #2b271e on light, cream #ece4d3 on dark (set via text-* on the caller).
 *
 * THE BOX IS TIGHT AROUND THE INK ON BOTH AXES — her answer of 11 September 2026, and then her
 * follow-up of the same evening. The vertical half is optical: `align-items: center` centres the
 * mark on the TEXT LINE, and a text line carries descender room under its baseline, so a mark
 * centred on that box sits visibly high beside the word it belongs to. The mark's own box has to
 * end where its ink ends.
 *
 * THE HORIZONTAL HALF CAME FROM HER CONTROLE, and it was the answer to a question rather than a
 * defect she could see: *"Is jullie 0,390 de inkt of de CSS-gap?"* Measured on both running
 * instances, it was the CSS gap — and this box was 60 wide around 49 of ink, so 5,5 units of
 * nothing travelled with the mark on each side. The reader therefore saw 13,47px at a wordmark of
 * 30 where the norm says 11,7. Her prediction was "≈ 13,5", to within 0,03px.
 *
 * Her repair is this box rather than a smaller gap — *"de doos strak trekken, niet het gat
 * verkleinen"* — because a box that lies about its own width goes on lying at every size.
 *
 * WHAT THAT COST, MEASURED BEFORE IT WAS CHANGED: on the landing the header's column is x=96 and
 * the mark's ink began at 97,37; the footer's at 97,19. Both are now ON the column, and the whole
 * `flushLeft` compensation that used to buy this for the chrome row is gone with them — the ink IS
 * the box now, so there is nothing left to compensate for.
 *
 * `preserveAspectRatio="xMidYMax meet"` no longer does anything, because a caller sizing by height
 * with `w-auto` gets exactly this ratio. It stays as the guard for a caller that ever forces a box
 * of a different shape: the slack would go above the mark and the bottom edge would stay put.
 *
 * THE NUMBERS ARE OURS, NOT HERS, AND THAT IS DELIBERATE. She writes `viewBox="0 0.95 16 18.5"`,
 * which is tight around the mark AS SHE DRAWS IT — on a 16 grid, small circle cy 4.6 r 3, big
 * circle cy 13.4 r 5.4, stroke 1.3. This mark is on 60×96 with different proportions (cy 23 r
 * 11.5 and cy 63 r 22, stroke 5), so her box applied here would be a 16-wide window onto a
 * 60-wide drawing and would show the corner. Her RULE — "strak om de vorm, inclusief de halve
 * streekbreedte" — transfers exactly; her numbers do not, and the arithmetic on this grid is:
 *
 *     top of the small circle      23 − 11.5 − 2.5  =   9.0
 *     bottom of the big circle     63 + 22   + 2.5  =  87.5   → 78.5 tall
 *     left of both circles         30 − 22   − 2.5  =   5.5
 *     right of both circles        30 + 22   + 2.5  =  54.5   → 49 wide
 */
export function BrandMark({
  className,
  style,
}: {
  className?: string;
  /** For a height that is COMPUTED — Tailwind cannot build an arbitrary class at runtime. */
  style?: React.CSSProperties;
}) {
  return (
    <svg
      style={style}
      viewBox="5.6899999999999995 9.19 48.620000000000005 78.12"
      preserveAspectRatio="xMidYMax meet"
      className={className}
      fill="none"
      stroke="currentColor"
      /* 4.62, NOT 5, since her card-and-weight decision: the mark's line reads too heavy beside a
         wordmark that no longer shouts. Her number is in SCREEN pixels — 1.5px down to 1.25px —
         and this one is in viewBox units, so it is arithmetic rather than a preference: the
         viewBox is 78.5 units tall and the header's mark is 0.85 x 25px = 21.25px, so
         1.25 x 78.5 / 21.25 = 4.62. At 5 it rendered 1.62px at the old 30px wordmark. Every other
         caller scales with it, as it always did. */
      strokeWidth={4.62}
      aria-hidden="true"
    >
      <circle cx="30" cy="63" r="22" />
      <g className="stroke-brand-dot">
        <circle cx="30" cy="23" r="11.5" />
      </g>
    </svg>
  );
}
