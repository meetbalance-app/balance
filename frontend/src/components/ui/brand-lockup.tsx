"use client";

import { BrandMark } from "@/components/ui/brand-mark";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";

/**
 * The mark and the word, as ONE object — the owner's ruling of 11 September 2026.
 *
 * WHY IT EXISTS. Five surfaces across two apps draw the logo on the left and the brand name on the
 * right, and measured on the running instances they had drifted apart in both dimensions that
 * matter. Nothing compared them, because each site spelled its own numbers:
 *
 *     surface                 word   mark ink   gap    mark/word   gap/word
 *     landing header            23       19,6     9        0,853      0,391
 *     landing footer            20       17,2     8        0,859      0,400
 *     landing thanks            22       26,2    10        1,190      0,455
 *     landing share card        30       34,3    12        1,145      0,400
 *     app chrome row            30       27,8     7        0,927      0,233
 *     app phone header          23       26,0    10        1,130      0,435
 *     app report paper          16       13,0     6        0,813      0,375
 *
 * THE RULE IS THE LANDING'S HEADER AND FOOTER, by the owner's choice: **the mark's ink is 0.85 of
 * the wordmark's size and the gap is 0.45 of it.** Those two surfaces already sat on it, so the
 * page a reader meets first does not move; everything else comes to it.
 *
 * THE GAP SAYS 0.45 AND IT USED TO SAY 0.39, AND NOTHING MOVED WHEN IT CHANGED. Her controle of
 * 11 September asked the question this pair of numbers could not answer for itself: *"Is jullie
 * 0,390 de inkt of de CSS-gap?"* Measured — it was the CSS gap, box to box, and the mark's box was
 * 60 wide around 49 of ink. So 5,5 units of nothing rode along on each side and the reader saw
 * 0,4496 of the wordmark, never 0,39. The table above was measured the same way, which is why the
 * landing "already sat on" a number it never drew.
 *
 * `brand-mark.tsx` now carries a box that is tight on both axes, so this gap IS what a reader
 * sees, and the constant was re-based to the value the landing has always shown — 0,4496, written
 * as 0.45, which lands the landing header within 0,01px of where it was. The other reading (tighten
 * the box and keep 0.39) was the literal instruction and was NOT taken: it would have pulled every
 * lockup 0,0596 × the wordmark tighter, and the ruling this component exists to serve is that the
 * landing does not move.
 *
 * THE CHROME ROW IS WHY THIS IS A COMPONENT AND NOT A CONVENTION. Its wordmark went from 20 to 30
 * on 11 September and its gap stayed at 7 — at 20 that was 0,35 and in the pack, at 30 it is 0,23
 * and the tightest in the tree. Nobody decided that. The two numbers sat on different lines of the
 * same file and only one of them was changed, which is exactly what a shared component removes.
 *
 * A CALLER GIVES A SIZE AND NOTHING ELSE. There is no prop for the mark's height, none for the
 * gap, and since the mark's box became its ink there is no `flushLeft` either — a prop is a second
 * place to put a number, and that one existed only to undo air the box no longer carries.
 *
 * THE LANDING KEEPS ITS OWN COPY (`landing/src/Brand.tsx`). It builds separately, with its own
 * theme module and no Tailwind, so it cannot import this — but it carries the same two constants
 * and the same reasoning, and `scripts/check_brand_lockup.py` compares them.
 */

/* NOT EXPORTED, and that is the point: nothing in TypeScript reads these two — the component
   below is the only consumer, and `scripts/check_brand_lockup.py` reads them out of the
   SOURCE to compare this file against the other app's copy. An export would be a second way
   in, and a second way in is how the numbers came apart in the first place. */
/** The mark's INK height, as a fraction of the wordmark's font size. */
const LOCKUP_MARK_RATIO = 0.85;
/** The space between the mark's INK and the word, as a fraction of the wordmark's font size. */
const LOCKUP_GAP_RATIO = 0.45;

/** Two decimals, so a 23px wordmark does not print a mark height of 19.549999999999997. */
const round = (value: number) => Math.round(value * 100) / 100;

export function BrandLockup({
  size,
  className,
}: {
  /** The wordmark's font size in px. Everything else on this lockup is derived from it. */
  size: number;
  className?: string;
}) {
  const t = useT();
  const markHeight = round(size * LOCKUP_MARK_RATIO);
  const gap = round(size * LOCKUP_GAP_RATIO);

  return (
    <span className={cn("inline-flex items-center", className)} style={{ gap: `${gap}px` }}>
      {/* CENTRED, and the tight box is what makes that right. `align-items: center` puts the
        mark's box middle on the word's box middle; the mark's box IS its ink since 11 September,
        and a wordmark line box carries its ink centred (measured at 30px Lora: 3.00px of air above
        and 3.00px below). So both inks land on one middle — measured at 0.01px apart.
        Do not reach for `baseline` here. It was tried, on her §3, and it puts the mark 2.90px
        high: the word's round letters overshoot the baseline and the mark then hangs above them. */}
      <BrandMark
        className={cn("w-auto text-brand-ink dark:text-brand-cream")}
        style={{ height: `${markHeight}px` }}
      />
      {/* The three values that make a wordmark a wordmark come from the tokens, not from here.
        Two of the five sites spelled 600 and -0.012em out and one read the tokens; they agreed,
        which is luck rather than a mechanism. */}
      <span
        className="font-logo lowercase leading-none text-brand-ink dark:text-brand-cream"
        style={{
          fontSize: `${size}px`,
          fontWeight: "var(--wordmark-weight)" as unknown as number,
          letterSpacing: "var(--wordmark-tracking)",
        }}
      >
        {t("common.brandName")}
        {/* The dot keeps its own brand token in both themes — a brand decision, not a formatting
          detail, and the one part of the wordmark that is not the typeface. */}
        <span className="text-brand-dot-text">.</span>
      </span>
    </span>
  );
}
