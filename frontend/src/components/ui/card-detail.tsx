"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useCardRest } from "@/hooks/use-rest-mode";
import { cn } from "@/lib/utils";

/**
 * Everything a card shows that is DETAIL — R17, and step 1 and 2 of Zen.
 *
 * Her test: would you read this out if someone asked how things stand? If yes it stays; if no it
 * is detail. So a title, the answer, the reading line and the one shape that gives the answer its
 * form remain, and sub-titles, row lists, tabs, legends, footers, provenance and timestamps go.
 *
 * THE ZEN STEP TABLE (`SPEC/beweging.md`), and this component owns the first two rungs of it:
 *
 *   1  detail: opacity 1->0, blur 0->5px      200ms  after --d
 *   2  card:   grid-template-rows 1fr->0fr    560ms  after --d
 *   3  card skin: ground, border, shadow      560ms  after --d      (globals.css)
 *   4  the room: page ground                  760ms  after 200ms    (globals.css)
 *
 * Out of Zen the same four in reverse, and the content comes back at `--d + 220ms` — otherwise
 * the text is there before there is room for it and it jumps.
 *
 * WHY THIS IS CSS AND NOT framer. It was framer: the block left the DOM and `AnimatePresence`
 * faded the exit. That gave step 1 and nothing else — the card's height simply snapped, which is
 * step 2 missing, and it is the step that makes Zen read as one movement instead of a flicker.
 * A grid row from `1fr` to `0fr` is the one collapse that works on content of unknown height, and
 * as CSS it also inherits the `prefers-reduced-motion` clamp in `globals.css` for free, which the
 * framer version did not (framer writes its values onto the element from JS, past any stylesheet).
 *
 * THE THREE STATES, and the two problems that make the middle one necessary:
 *
 *   open       `display:grid`, rows `1fr`, overflow VISIBLE
 *   collapsing rows `0fr`, overflow HIDDEN                  <- for 560ms + --d
 *   closed     `display:none`
 *
 * Overflow has to be hidden while collapsing or the content spills out of the shrinking row. It
 * may NOT stay hidden when open: pattern-C drawers hang off `top: calc(100% + 1px)` of their card
 * and three of them (Geldstroom, Uitgavenpatroon, Terugkerend) sit inside a detail block, so a
 * permanent clip would cut every one of them off. And the wrapper has to reach `display:none` at
 * the end, or a collapsed block still takes one of the card's flex `gap`s with it — on the KPI
 * card that is eight leftover gaps, which would undo the 160px Zen card outright.
 */
export function CardDetail({
  children,
  className,
  itemClassName,
  axis = "column",
}: {
  children: React.ReactNode;
  className?: string;
  /**
   * Classes for the OUTER box — the one that is the caller's flex or grid ITEM.
   *
   * `className` deliberately lands two levels in, on the content, so that a border or a padding
   * cannot hold the collapsing track open (the note further down measures what that cost). That
   * is right for everything that DRAWS, and wrong for the one class that is about the item's
   * relationship to its siblings: `min-w-0`.
   *
   * A flex item's automatic minimum width is its content, so a detail block sitting in a flex row
   * cannot shrink below its own text unless something says it may. Veilig's reading line stands
   * beside a 40px figure with exactly that class on it, and moving the line inside `CardDetail`
   * without it would let a long sentence push out of the card on a narrow screen — a change to
   * the card's FULL state, made in the course of changing its resting one.
   *
   * Deliberately not applied to every `axis="row"` block instead, which was the first shape of
   * this: the one such block on the board is Vermogen's 1px divider, and letting that shrink
   * below its own pixel would take the rule off the card.
   */
  itemClassName?: string;
  /**
   * WHICH WAY THIS BLOCK COLLAPSES, and it has to be told because it cannot see.
   *
   * The grid collapse above shrinks a ROW — right for the ordinary case, where a card stacks its
   * detail under its answer. In a horizontal row it frees nothing: the block keeps its full flex
   * share the whole time and then vanishes at `display: none`, so a sibling sized `flex-1` sits
   * at its old width for the entire transition and jumps in one frame at the end.
   *
   * Measured on Vermogen, whose line shares a row with the detail column: the line held 172px
   * for ~700ms and then snapped to 385px. That is the whole of what read as jank on that card —
   * not a slow animation but a still image followed by a jump.
   *
   * `axis="row"` collapses `grid-template-columns` instead, which is the exact mirror, so the
   * neighbour grows over the same `--t-vorm` rather than waiting for it.
   */
  axis?: "column" | "row";
}) {
  // Per CARD, not per dashboard: a card the reader kept full ignores the switch.
  const rest = useCardRest();

  /* TWO FLAGS, BECAUSE LEAVING THE FLOW AND COLLAPSING ARE DIFFERENT EVENTS.
     `open` drives the grid track; `closed` drives `display`. Keeping them apart is what lets the
     block be worth nothing when collapsed AND still animate on the way back — the two properties
     that seemed to be in conflict for two rounds.

     Collapsing:  open→false first (the track animates while the block is still in flow), then
                  closed→true when it is over, at which point the block stops being a flex item
                  and stops claiming a gap.
     Expanding:   closed→false first (back in the flow, still at 0fr, nothing visible), then
                  open→true on a LATER FRAME so there is a layout to interpolate from.

     What the track needs on the way back is a 0fr box the browser has COMPUTED. Setting `display`
     and the track in one commit gives it one style change with nothing between them, and it
     snaps — the same failure as animating out of `display:none`, through a different door. */
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(!rest);
  const [closed, setClosed] = useState(rest);
  useEffect(() => {
    if (rest) {
      setOpen(false);
      /* `--t-vorm` plus the largest `--d` the ceiling allows. Reading the real duration back off
         the element would be exact and would also mean a `transitionend` per block per switch,
         ~45 of them; both numbers are fixed, so the sum is too. */
      const id = window.setTimeout(() => setClosed(true), 630);
      return () => window.clearTimeout(id);
    }
    setClosed(false);
  }, [rest]);

  /* THE GAP GOES WITH THE BLOCK, and without this the whole board jumps at the end.
     A collapsed block leaves the flow at `display: none`, and in that one frame the card stops
     paying for the gap that stood above it. Measured on the Zen switch, every card that carries
     detail blocks did it at the same instant — 768ms — and by exactly `gap x blocks`: Vermogen 10
     (1 x 10px), Geldstroom 26 (2 x 14), Spaardoelen 34 (2 x 17). Eight of fourteen cards, which is
     why it read as the whole board settling at once.
     So the block cancels its own gap while it shrinks, with a negative margin on the same clock.
     By the time it leaves the flow there is nothing left to hand back.
     ONLY WHEN A VISIBLE SIBLING PRECEDES IT: the first child of a column has no gap above it, and
     a negative margin there would pull it out of its own card. */
  const [gapToCancel, setGapToCancel] = useState<{ size: string; side: "before" | "after" } | null>(
    null,
  );
  useLayoutEffect(() => {
    if (!rest) {
      setGapToCancel(null);
      return;
    }
    const el = ref.current;
    const parent = el?.parentElement;
    if (!el || !parent) return;
    const firstVisible = (n: Element | null) => {
      let k = n as HTMLElement | null;
      while (k && k.offsetParent === null) k = k.nextElementSibling as HTMLElement | null;
      return k;
    };
    /* WHICH SIDE THE GAP IS ON, and it is not always above. A block in the middle or at the end of
       a column is preceded by something, and the gap that disappears with it is the one above it.
       A block that is FIRST has no gap above — its gap sits below, between it and whatever follows.
       Measured on Geldstroom, where the bar is the first child of a 7px band: the stems grew
       smoothly to 35px and then took 7 in the frame the bar left the flow, which is the whole of
       the movement the owner could still see inside that one card. */
    let previous = el.previousElementSibling as HTMLElement | null;
    while (previous && previous.offsetParent === null) {
      previous = previous.previousElementSibling as HTMLElement | null;
    }
    const next = firstVisible(el.nextElementSibling);
    const side: "before" | "after" | null = previous ? "before" : next ? "after" : null;
    if (!side) return;
    const cs = window.getComputedStyle(parent);
    const gap = axis === "row" ? cs.columnGap : cs.rowGap;
    if (gap && gap !== "normal" && parseFloat(gap) > 0) setGapToCancel({ size: gap, side });
  }, [rest, axis]);

  /* A FORCED REFLOW, NOT A FRAME — and the difference is the whole of this fix.
     This began as two `requestAnimationFrame`s, on the reasoning that a frame between the two
     commits gives the browser a resolved 0fr box to animate out of. Measured, the return did not
     interpolate AT ALL: a property-level frame trace of Terugkerend went from
     `display:none / 0fr` straight to `display:grid / 525px` in one step, with no value in
     between (`harness/design/zen-193.mjs`).
     The reason is that rAF does not promise a paint. It is throttled — measured here at four
     callbacks in 148ms and then silence — and when the two commits land in the same style change
     there is nothing to transition from. A correctness property may not rest on a frame arriving.
     Reading `offsetHeight` flushes style and layout SYNCHRONOUSLY, so the 0fr box is computed
     whether or not anything is painted. That is what a transition actually needs: not a previous
     picture, a previous computed value. */
  useLayoutEffect(() => {
    if (rest || closed || open) return;
    const el = ref.current;
    if (!el) return;
    void el.offsetHeight;
    setOpen(true);
  }, [rest, closed, open]);

  /* Visible only when it is open AND has finished moving — see the note below on the three
     pattern-C drawers that live inside a detail block. */
  const settled = open === !rest;

  return (
    <div
      ref={ref}
      data-detail-collapse=""
      /* AND NO MARGIN CANCELLATION, which was the other way this was attempted. Cancelling one
         gap's worth on the block, interpolated alongside the collapse, measured worse (34→113 on
         Terugkerend) because it computed from `--cg` — 17px, while eleven of fifteen cards set
         their own gap of 8-16 with a utility class. Sound idea, constant describing something the
         cards do not use; `--cg` has since been retired. Leaving the flow removes the gap outright
         and needs no constant at all. */
      /* Collapsed content is not content: it is out of the reading order and out of the tab
         order, which `inert` does in one attribute where `aria-hidden` would leave the buttons
         inside it focusable. */
      inert={rest ? true : undefined}
      className={cn(
        "grid duration-[var(--t-lade)] ease-vorm",
        axis === "row"
          ? "transition-[grid-template-columns,margin-inline-start,margin-inline-end]"
          : "transition-[grid-template-rows,margin-block-start,margin-block-end]",
        /* HIDDEN WHILE IT MOVES, VISIBLE WHEN OPEN AND STILL. It may not stay hidden when open:
           three pattern-C drawers hang off `top: calc(100% + 1px)` of their card from inside a
           detail block, and a permanent clip cuts every one of them off. `overflow: hidden` also
           makes the element a scroll container, whose automatic minimum size is 0 rather than its
           min-content height — which is how Vermogen's footer line once clipped its own text
           inside a card whose height is pinned by `align-items: stretch`. */
        settled && !rest ? "overflow-visible" : "overflow-hidden",
        /* OUT OF THE FLOW ONLY ONCE IT HAS FINISHED COLLAPSING. A block at `0fr` is still a flex
           item, so it still claims one of the card's gaps. Measured with `harness/design/vorm-lijn.mjs`
           on both themes: SEVEN cards sat 27 to 54px from their own card's bottom edge against the
           17px the rule allows — Prognose 54, Begrotingen 41, Trends 40, Terugkerend 36,
           Spaardoelen 34, Beleggingen 28, Inkomstenbronnen 27. With this, all 18 `onder` shapes
           seat at 17. (It read "eight cards" from an earlier estimate; the count is what the
           harness prints, and a number in a comment that sits one off the measurement is how the
           60-against-66 started.)
           Removing the block at the END of the collapse takes that space away; entering
           `display:none` at the START is what made the return impossible to animate. Both, in the
           right order — and the return is NOT solved: see `deferred-issues.md`. */
        closed && "hidden",
        itemClassName,
      )}
      style={{
        ...(axis === "row"
          ? {
              gridTemplateColumns: open ? "1fr" : "0fr",
              marginInlineStart:
                !open && gapToCancel?.side === "before" ? `-${gapToCancel.size}` : undefined,
              marginInlineEnd:
                !open && gapToCancel?.side === "after" ? `-${gapToCancel.size}` : undefined,
            }
          : {
              gridTemplateRows: open ? "1fr" : "0fr",
              marginBlockStart:
                !open && gapToCancel?.side === "before" ? `-${gapToCancel.size}` : undefined,
              marginBlockEnd:
                !open && gapToCancel?.side === "after" ? `-${gapToCancel.size}` : undefined,
            }),
        transitionDelay: "var(--d)",
      }}
    >
      {/* THE GRID ITEM CARRIES NOTHING OF THE CALLER'S, and that is what lets the track reach
        zero. `min-h-0` frees the item's CONTENT to shrink, but a border, a padding or a margin
        are not content — they hold the box open at exactly their own size, and the collapse then
        stops there and releases the rest in the frame it leaves the flow.

        Measured on the Zen switch: `kpi-hero`'s insight line bottomed out at 1px of rule plus 9px
        of padding and sat at 10px from 385ms until it vanished at 778ms; `safe-to-spend`'s buffer
        line did the same at 1 + 9 + 2 = 12px. Two cards in one row, each holding its own card
        open, and the pair jumped 19px together at the end of every switch into Zen. Eight cards
        on the board show the same shape.

        So the caller's className moves one level in, where it belongs: whatever it brings is
        inside a box the track may take to nothing. */}
      <div className={axis === "row" ? "min-w-0" : "min-h-0"}>
        <div
          className={cn(
            /* Step 1 — the detail, ON THE SAME 560 AS THE CARD, and that is her correction of
               16 August after the frames were read. It used to run at 200ms and lead, on the
               reasoning that the card may not shrink around legible text. Measured, that produced
               the opposite of one movement: the detail was gone by 200ms and the card then spent
               another 360ms closing over roughly 100 CSS px of NOTHING. A hard cut followed by a
               slow shrink of an empty box. Content leaves WITH the card, not before it. */
            "transition-[opacity,filter] duration-[var(--t-lade)] ease-vorm",
            /* `filter-none` AWAKE, NOT `blur-0`. Any filter but `none` makes this layer the
              containing block of what is absolutely placed inside it, and a card's drawer is: the
              recurring card's "still to come this month" hung from this layer instead of the card,
              a box narrower than the card and starting inside it (the owner's screenshot, 27
              September 2026). `none` interpolates with `blur(5px)` as blur(0), so Zen still fades. */
            rest ? "opacity-0 blur-[5px]" : "opacity-100 filter-none",
            className,
          )}
          style={{
            /* Coming back, the content waits for the room: `--d + 220ms`. Going away it leads,
               so it takes `--d` alone. */
            transitionDelay: rest ? "var(--d)" : "calc(var(--d) + 220ms)",
          }}
        >
          {children}
        </div>
      </div>
    </div>
  );
}
