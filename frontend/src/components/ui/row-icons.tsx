import type { SVGProps } from "react";

/**
 * The glyphs the header's chrome row draws itself.
 *
 * WHY NOT LUCIDE. Each of these replaces a lucide shape that said the wrong thing at 13px, and
 * the fault was never the drawing — it was the count. The rule this row follows: **at most three
 * shapes per glyph** (a repeated pattern — three bars, the sun's rays — counts as one), **one
 * plane, no sign inside a sign**, and a small icon draws **what you get**, not the object that
 * contains it. A sheet with bars in it is two metaphors in one 13px box; the bars alone are the
 * figures the button leads to.
 *
 * THEY ARE DRAWN ON viewBox 16, which is the whole reason `stroke16()` must NOT be used on them.
 * That helper exists to make a lucide shape (24-unit grid) paint the same line as a 16-unit one;
 * feeding it a shape that is already on 16 doubles the correction and the stroke comes out thick.
 * These take `strokeWidth={1.3}` straight — 1.30px of ink at the row's 16px, where the shape and
 * its grid are the same size and nothing rounds.
 *
 * The call shape is deliberately a lucide call shape (`size`, `strokeWidth`, `className`,
 * `aria-hidden`), so swapping one in at a call site changes the import and nothing else.
 */

interface RowIconProps extends Omit<SVGProps<SVGSVGElement>, "size" | "strokeWidth"> {
  size?: number;
  strokeWidth?: number;
}

function RowIcon({ size = 16, strokeWidth = 1.3, children, ...rest }: RowIconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      {...rest}
    >
      {children}
    </svg>
  );
}

/**
 * Help — an open book: a spine and two leaves.
 *
 * The spine is not decoration. Without that first stroke the shape reads at 13px as a rectangle
 * with a line down the middle; it only worked on the enlargement.
 */
export function RowBook(props: RowIconProps) {
  return (
    <RowIcon strokeLinecap="round" strokeLinejoin="round" {...props}>
      <path d="M8 5v8" />
      <path d="M8 5C6.5 3.9 4.6 3.4 2.6 3.5v8c2-.1 3.9.4 5.4 1.5" />
      <path d="M8 5c1.5-1.1 3.4-1.6 5.4-1.5v8c-2-.1-3.9.4-5.4 1.5" />
    </RowIcon>
  );
}

/**
 * Reports — three bars, and nothing around them.
 *
 * It replaces a sheet with a folded corner that had the bars drawn inside it. A sheet says
 * "file"; what is behind the button is figures. Six shapes became one pattern.
 *
 * THE BARS SPAN THE BOOK'S WIDTH, 2.6 to 13.4, and that is the geometry from her complete header
 * of 9 September rather than a preference. Ours stood at 4.4 to 11.6 — narrower than every other
 * glyph in the row — so the reports button read as a smaller mark beside its neighbours even
 * though its box was the same 24. "De staafjes staan nu even breed als het boek" is the whole
 * change, and the bars grew taller with it (12.9 baseline, tallest to 3.5).
 */
export function RowBars(props: RowIconProps) {
  return (
    <RowIcon strokeLinecap="round" {...props}>
      <path d="M2.6 12.9V9.2M8 12.9V3.5M13.4 12.9V7" />
    </RowIcon>
  );
}

/**
 * Budgets — ONE envelope, which is the thing the screen is named after.
 *
 * IT REPLACES A STACK OF TWO (lucide's `Mails`), and the count was the defect. Two envelopes say
 * "messages"; the screen divides a month's money into envelopes and the reader is looking at one
 * of them at a time. Her complete header of 9 September: "de envelop is er één in plaats van
 * twee." Before `Mails` it was a piggy bank, which said saving up — a third idea again.
 *
 * The flap is drawn as an open V rather than a closed triangle: a closed one adds a second plane
 * inside the first, which is the "no sign inside a sign" rule this set is built on.
 */
export function RowEnvelope(props: RowIconProps) {
  return (
    <RowIcon strokeLinecap="round" strokeLinejoin="round" {...props}>
      <rect x="2.6" y="3.6" width="10.8" height="8.8" rx="1.2" />
      <path d="M3.3 4.4 8 8.3l4.7-3.9" />
    </RowIcon>
  );
}

/**
 * Customise the cards — two unequal panes.
 *
 * It replaces four equal squares. Four equal squares say "four things"; two unequal ones say
 * "arrangement", which is what the button changes.
 *
 * THE TWO PANES NO LONGER TOUCH. Hers of 9 September: 4.2 wide with 2.4 between them, where ours
 * were 4.8 wide with 1.2 — and at 1.2 the two strokes of 1.3 nearly meet, so at the row's 16px
 * the gap closed and the pair read as one block with a line in it. Her own words for the rule the
 * shape follows: "twee vormen houden op elke maat lucht tussen hun randen; vier niet." The radius
 * comes down to .9 with the width, so the corner keeps its proportion.
 */
export function RowLayout(props: RowIconProps) {
  return (
    <RowIcon strokeLinejoin="round" {...props}>
      <rect x="2.6" y="3.2" width="4.2" height="9.6" rx=".9" />
      <rect x="9.2" y="3.2" width="4.2" height="5.4" rx=".9" />
    </RowIcon>
  );
}

/**
 * The board at rest is OFF — a stack, the three layers the board still shows you.
 *
 * IT IS THE OTHER HALF OF THE ZEN CONTROL, and it exists because that control stopped being one
 * button. Her complete header of 9 September draws the board's state as a two-segment pill: this
 * stack for "Alles", the feather for "Zen", with the segment you are IN filled. A single toggle
 * has to draw the state it is in and be pressed to leave it, which is one glyph doing two jobs;
 * two segments say both states at once and the reader picks one.
 *
 * Three strokes, one plane, no sign inside a sign — the same rule the rest of the set follows.
 */
export function RowStack(props: RowIconProps) {
  return (
    <RowIcon strokeLinejoin="round" {...props}>
      <path d="M8 3.2 13.4 5.2 8 7.2 2.6 5.2z" />
      <path d="M2.6 7.9 8 9.9l5.4-2" />
      <path d="M2.6 10.6 8 12.6l5.4-2" />
    </RowIcon>
  );
}

/**
 * Theme, in its "follow the room" state — a circle with one half filled.
 *
 * It replaces the monitor, and ONLY the monitor: the sun and the moon stay, and the button still
 * cycles and still shows the state it is in.
 *
 * This is the one place in the set where a fill belongs to the shape, because the boundary
 * between light and dark IS the sign. It is now the ONLY fill in the row: the Zen toggle used to
 * say "switched on" with a filled ground, and her revision of 25 August 2026 replaced that with a
 * ring, so there is no longer a second reading of a filled shape to be confused with.
 */
export function RowContrast(props: RowIconProps) {
  return (
    <RowIcon {...props}>
      <circle cx="8" cy="8" r="5.2" />
      <path d="M8 2.8a5.2 5.2 0 010 10.4z" fill="currentColor" stroke="none" />
    </RowIcon>
  );
}

/**
 * Zen, the state the board is in when it is at rest — a feather.
 *
 * HER PATH, NOT LUCIDE'S, and the difference is measurable rather than aesthetic. lucide draws its
 * feather corner to corner (ink from 2,22 to 22,2 on the 24 grid), so its tight axis is the
 * DIAGONAL, which no bounding box reports: at 16px inside the row's 24px box the furthest ink
 * stood 1.92px from the edge, and the owner saw it as a feather pressed against its ring. The
 * answer at the time was to shrink the glyph to 14 and scale the stroke back up to keep its
 * 1.30px — two corrections for one mismatch, and a glyph a size smaller than its six neighbours.
 *
 * Her own drawing leaves 2.77px at the same 16px, because her ink does not reach the corners
 * (x 3.2-12.2, y 3-13.2 in a 16 box). So "de veer onveranderd op 16px" is buildable exactly as
 * she writes it once the path is hers, and both corrections go away with it.
 *
 * `strokeLinecap`/`strokeLinejoin` round, which the other four in this set do not set: lucide
 * defaults to round and her `<svg>` states it, so leaving it off would be the one change this
 * swap is not allowed to make ("de tekens in de icoonrij" is on her do-not-touch list).
 */
export function RowFeather(props: RowIconProps) {
  return (
    <RowIcon strokeLinecap="round" strokeLinejoin="round" {...props}>
      <path d="M11.5 3C8 4 5.5 6.5 4.2 10.2M12.2 3.2c1 3.4-.6 7-3.8 8.4-1.6.7-3.2.6-4.4-.1" />
      <path d="M3.2 13.2l2.5-2.5" />
    </RowIcon>
  );
}

/**
 * Cover the amounts — the slide.
 *
 * Her build letter of 21 September 2026 (second version) took the struck eye out of this row —
 * a sign inside a sign, five shapes, the object instead of what you get — and two shapes fell on
 * the way to this one: four dots on a line read at 17px as the card menu's ⋯, and a cloche was a
 * kitchen object. The slide draws the act: the plane the amount stands on, and a plate that
 * slides over it. Parked left, the figures show; slid across, they lie underneath. The state is
 * where the plate is, not a second drawing, and the plane stays in both — it is the ground, not
 * the state. Centre 8.0, height 9.2, so it fills its box at the row's own height. The plate's
 * width moves with the amounts: `--t-lade`, `--ease`. `covered` is the state; the caller says
 * the action in the name and `aria-pressed`.
 */
export function RowCover({ covered = false, ...props }: RowIconProps & { covered?: boolean }) {
  return (
    <RowIcon {...props}>
      <rect x="2.4" y="3.4" width="11.2" height="9.2" rx="1.6" />
      <rect
        x="3.5"
        y="4.5"
        width={covered ? 9 : 2.6}
        height="7"
        rx="0.8"
        fill="currentColor"
        stroke="none"
        style={{ transition: "width var(--t-lade) var(--ease)" }}
      />
    </RowIcon>
  );
}
