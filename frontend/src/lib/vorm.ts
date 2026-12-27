/**
 * R17's resting shape classes, as one source.
 *
 * `baan` is drawn on four cards — Veilig, Begrotingen, Valutarisico, and Terugkerend in its
 * `kort` form. Written out per card it was four copies of the same five values, and they had
 * already begun to drift: 8px/radius 3 on one, 8px/radius 4 on two, 3px/radius 999 on a fourth.
 * A class whose measurements live at each call site is a name, not a class.
 *
 * THE SHAPE NO LONGER THINS AT REST — the owner's ruling of 11 September 2026, and it takes a
 * parameter out of this function. It used to return 3px/radius 999 on the border colour when the
 * card was resting and 8px/radius 3 on the elevated ground when it was not, on the reasoning that
 * *"a thicker track becomes a second answer"* on a card showing one amount.
 *
 * Measured on the review instance, that reasoning did not survive contact: the bar under Vrij te
 * besteden went 8px to 3px on the switch while every other shape on the resting board — Vermogen's
 * line, Uitgavenpatroon's day strip — kept its weight, so the one card that thinned read as
 * unfinished rather than as quieter. R17 keeps *"the one shape that gives the answer its form"* on
 * a resting card; keeping it and then halving it is a second decision, and it is the one that went.
 *
 * ALL FOUR CARDS, THOUGH ONLY VEILIG WAS REPORTED. This function exists because those four had
 * already drifted apart once; repairing the reported one and leaving the other three at 3px would
 * rebuild exactly the drift it was written to end, and the next reader would "fix" it back.
 *
 * IT KEEPS ITS SHAPE — a function rather than a plain constant — because callers pass it around
 * as `baan().className` and `baan().style`, and because per-CARD rest (`useCardRest()`) is still
 * a real thing this file may have to answer to again. What it no longer does is ask.
 */
export function baan(): {
  className: string;
  style: { background: string };
} {
  return {
    /* 8px with a 3px radius, in both states: a tick has to stand ON this track and still read as
       a mark rather than as a segment, and that is as true of a resting card as of a working one. */
    className: "h-[8px] rounded-[3px]",
    style: {
      background: "rgb(var(--c-bg-elevated))",
    },
  };
}

/**
 * R17's `4px · deel` — parts that together make the whole, so there is no track under them.
 *
 * The distinction from `baan` is not decorative and R17 states it: if the parts fill the whole
 * there is no remainder to draw, so no track; if there IS a remainder, that remainder is half the
 * answer and the track is what shows it. Three cards draw `deel` — Beleggingen, Inkomstenbronnen
 * and Trends — and none of them had a resting state, so at rest each carried the same 8px bar as
 * its working self.
 *
 * NO CARD HAD THIS ONE RIGHT FIRST, unlike `baan` where Veilig was already correct and the values
 * could be lifted from it. Beleggingen and Inkomstenbronnen had the 2px gaps but no thinning;
 * Trends had neither, and carried a track it should not have. So the measures come from R17
 * directly (4px at rest, 8px working, 2px between), and this is the first place they exist as one
 * value rather than three copies.
 *
 * THE GAP IS THE SAME IN BOTH STATES. It separates the parts, and a separation that shrank with
 * the bar would stop separating exactly when the bar got small enough to need it most.
 */
export function deel(rest: boolean): { className: string } {
  return {
    /* No `background`: the parts ARE the bar. Radius stays on the outer corners at both sizes —
       a 4px pill row with square ends reads as a cut-off bar rather than a finished one. */
    className: rest ? "flex h-[4px] gap-[2px]" : "flex h-[8px] gap-[2px]",
  };
}
