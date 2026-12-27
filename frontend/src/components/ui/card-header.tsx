"use client";

import { useEffect, useState } from "react";
import { GripVertical, type LucideIcon } from "lucide-react";
import { cn, fitReadingLine, readingLineBudget } from "@/lib/utils";
import { CardDetail } from "@/components/ui/card-detail";
import { BoardCardMenu } from "@/components/ui/card-menu";
import { useDragHandle } from "@/hooks/use-drag-handle";
import { stroke16 } from "@/lib/icon-stroke";

interface CardHeaderProps {
  icon: LucideIcon;
  title: string;
  /** One line under the title — the period, a count, a qualifier. Never a figure. */
  subtitle?: React.ReactNode;
  /**
   * Let the subtitle WRAP and set it at the 12px reading size instead of the 11px qualifier.
   * Her anatomy defines both: an 11px qualifier in the head (a period, a count) and a 12px
   * reading line. A settings section's description is a 40-140 character sentence, which is
   * the second of those, so it takes that size and is allowed more than one line.
   */
  subtitleIsProse?: boolean;
  /** Sits beside the title inside the left group: a count pill, a chip. */
  badge?: React.ReactNode;
  /**
   * R16 — the card's ONE signal, carried by the icon tile, and its reason.
   *
   * "over" tints it clay (something crossed a line), "attention" bronze (something wants a
   * look), absent means the card is fine. At most one per card: two signals mean there is one
   * thing too many on the card, and a signal on every card tells the reader no more than none.
   *
   * ONE PROP, not two. The reason was optional beside an optional signal, so a card could set a
   * colour with no referent, compile, and pass every check — the rule was written in the sentence
   * above and enforced nowhere, which is the shape this repository keeps finding. Bound together
   * the compiler is the rule: there is no way to say "over" without saying why.
   *
   * Two optional props could not express it. `signal={x ? "over" : undefined}` never narrows to
   * one arm of a discriminated union, so a required-when-set pair would have rejected every real
   * call site. An object the card either has or does not have says the same thing and fits how
   * the cards actually compute it.
   *
   * `reason` is the sentence a screen reader gets, and the SAME sentence belongs in the reading
   * line for everyone else — that half is a duty of each card and no type can carry it.
   */
  signal?: { kind: "over" | "attention"; reason: string };
  /**
   * The card's own control — the chevron of a drawer, the stepper of Trends, a year switch.
   *
   * IT IS NO LONGER THE ONLY THING ON THE RIGHT, and that is her ruling of 16 August
   * (`SPEC/kaartmenu.md`), which deliberately amends A7. A7 said one control per card head, and
   * on Trends the stepper stood where the ⋯ stands elsewhere. The amendment: **a control serves
   * the CONTENT, the menu serves the CARD**, and every card has a card. So the right-hand side
   * is a row — `[own control] [menu]`, gap 4, menu always outermost.
   *
   * WHAT WAS REJECTED, because it is the obvious answer and it is wrong: swapping the two, so
   * the ⋯ replaces the chevron on hover. What sits here now is the most-used button on the card
   * and the menu is the least-used, so swapping means you must put the pointer on the card
   * before you can open your own drawer — the rare gesture displacing the daily one — and you
   * cannot know which of the two is under your cursor until you arrive.
   */
  action?: React.ReactNode;
  /**
   * The BEHAVIOUR for this card's one menu entry — never its label.
   *
   * The label comes from the closed table in `card-menu.tsx`, keyed on the card's own id, so a
   * card can supply what the entry does and not what it says. A card the table does not name
   * gets a two-item menu whatever it passes here.
   */
  menuAction?: () => void;
  /**
   * THE RIGHT-HAND THING IS AN INDICATOR, NOT A CONTROL — her correction of 16 August, and it
   * splits her one rule into three cases.
   *
   * The reserved slot exists because swapping a CONTROL for the menu on hover would put the rare
   * gesture in front of the daily one, and you cannot know which is under the cursor before you
   * arrive. Neither argument survives for an indicator: you read it, you do not press it, so
   * nothing is lost while your pointer is on the card.
   *
   *   1  a control  → row `[control] [menu]`, gap 4, slot always reserved   (the default)
   *   2  an indicator → it stays where it is and CROSS-FADES with the ⋯ on hover, no slot
   *   3  nothing    → the ⋯ appears on hover in that place                  (the default)
   *
   * Case 2 is the same shape as A5, where the icon tile cross-fades with the six drag dots — the
   * pattern was already in the house, which is what makes it the right answer here.
   *
   * WATCH CASE 1's POPULATION. Taking the menu off the top band removed both cards the rule was
   * written about, so `[control] [menu]` is now visible on the category-trend card alone — the rule
   * went from the main case to an edge case without its text changing. If that card ever loses
   * its header control too, case 1 is a rule with no instance, and a rule nothing exercises is
   * one nobody notices has stopped being true.
   */
  actionIsIndicator?: boolean;
  /** A settings SECTION is an h2 on its page; a card inside a dashboard is an h3. */
  headingLevel?: 2 | 3;
  /**
   * 13 or 14 — and it does NOT follow the card measure, though her G4 says it does.
   *
   * A SECOND docstring stood above this one saying the opposite: that 13 is the masonry measure
   * and 14 the full-width one. It was the reading this one replaced, left in place, so the prop
   * carried its own correction and the thing it corrected, and only the second was true.
   *
   * Measured on her ijkpunt: Geldstroom 14, Uitgavenpatroon 14, Transacties 13 — and Transacties
   * is a full-width card. So the glyph is a per-card choice, not a consequence of the band. Her
   * `waarden.json` gives all three 14; her drawing gives two. Reported; the ijkpunt wins (R0).
   */
  iconSize?: 13 | 14;
  className?: string;
}

/**
 * The shared card head — zone 1 of the three every list card has (head / answer / detail).
 *
 * Ten cards each drew their own: 32px tiles on `text-primary/5`, 16px sans titles, subtitles
 * at 12px, and a right-hand slot that was sometimes a control and sometimes a total. That
 * last one is the rule this exists to enforce: **no figures in a head.** A number on the
 * right of the head competes with the card's own answer directly below it, and in several
 * cards it WAS the answer, printed twice.
 *
 * Sizes come from her markup: a 27px tile on `--c-bg-elevated`, a serif 17px title carrying
 * the numeral weight and tracking, an 11px subtitle 2px under it.
 */
/**
 * An array of CLAUSES, or an array of React nodes?
 *
 * Both are arrays, and treating the second as the first drops every node in it — which is what
 * happened: Begrotingen builds its reading line from nodes (a `data-testid` span mid-sentence),
 * and one `Array.isArray` check silently emptied it. Only an array whose every entry is a string
 * or a skipped-case falsy is a clause list; anything holding a node is rendered as it was
 * written, because a node cannot be cut on a clause boundary without knowing which node is which.
 */
function isClauseList(note: unknown): note is (string | null | undefined | false)[] {
  return (
    Array.isArray(note) &&
    note.every((c) => typeof c === "string" || c === null || c === undefined || c === false)
  );
}

export function CardAnswer({
  value,
  note,
  signal,
  tone,
  className,
  valueClassName,
  prose,
  noteLines = 1,
}: {
  value: React.ReactNode;
  /**
   * The reading of the figure, never a second figure.
   *
   * Pass an ARRAY of clauses in reading order and R18's budget applies itself: the renderer
   * measures the card and drops clauses from the back until the rest fits on one line, never
   * shortening at the front and never using an ellipsis. That is her rule as a render condition
   * rather than a design judgement — before it, a card whose line wrapped was a question for the
   * designer, and the answer had to be found again for the next card, in twenty-two languages.
   *
   * A single node still works and is left alone: some cards build a reading line out of JSX
   * (a dotted underline mid-sentence, a marker replacing a span), and those cannot be cut on a
   * clause boundary without knowing which node is which.
   */
  note?: React.ReactNode | (string | null | undefined | false)[];
  /**
   * THE CARD'S SIGNAL, so its reason LEADS the reading line — her ruling of 11 August.
   *
   * The rule: a card with a signal has a reason, the reason is a clause, and that clause is
   * never shed. Clauses are dropped from the BACK, so a reason at the back is the first thing a
   * narrow column throws away — and then the tile is a colour that explains nothing, which is
   * the state the whole rule exists to prevent, made conditional on the column width.
   *
   * PREPENDED HERE rather than typed at the front of every note. `fitReadingLine` assigns
   * `parts[0]` without measuring it and iterates from index 1, so the first clause survives any
   * width; putting the reason there makes "the reason survives" a property of the renderer
   * instead of a habit of whoever wrote the array. It also works on the node arm, where a card
   * builds its line out of JSX and there is no array to put anything at the front of.
   *
   * What this does NOT make impossible is passing the signal to the head and forgetting it here.
   * Two sibling components cannot check each other — `CardHeader` is an ancestor of `CardAnswer`
   * in none of the six cards that render both — so that half is a gate
   * (`check-signal-reason-first.mjs`), and this half is construction.
   */
  signal?: { kind: "over" | "attention"; reason: string };
  tone?: "expense" | "income";
  className?: string;
  /**
   * For the FIGURE alone, not the block. Valutarisico needs it: a stale rate dims the amount and
   * ADDS a warning, and dimming the block took the warning down with it.
   */
  valueClassName?: string;
  /**
   * THE ANSWER IS A SENTENCE, not a figure — and exactly one card on the board is like that.
   *
   * Her ruling on Inzichten: "Eén observatie in woorden — de enige kaart waar het antwoord een
   * zin is en geen getal. Daarom Newsreader 20px, niet 30px: de maat is voor bedragen." So the
   * three things this block does for a number are all wrong here: 30px is the amount size and
   * claims a figure, `num tabular` reserves uniform digit advances in prose that has none, and
   * `whitespace-nowrap` (R8: an amount never wraps) would push a sentence off the card.
   *
   * A prop rather than a `valueClassName` override, because two of those three cannot be undone
   * by adding a utility — `whitespace-nowrap` and `text-[30px]` would both have to LOSE to a
   * later class, and which one wins depends on the order Tailwind generated them in.
   */
  prose?: boolean;
  /**
   * How many lines the READING LINE may use for its budget. One by default, which is R18: a
   * reading line that wraps is a line that should have shed a clause.
   *
   * Two exists for one shape — a clause that is a SENTENCE rather than a qualifier. On Terugkerend
   * that is the lit tile's reason since #1818: "Voorbeeldverzekeraar: 40% more expensive than last
   * year, € 140 a month instead of € 100" names one item and its own two amounts, and with one
   * line of budget the month behind it, her R18 anchor, would be shed for it. (Before #1818 it was
   * the year-over-year total, "€ 1.164 meer dan vorig jaar …"; that now stands on a line of its
   * own under the amount, outside the reading line.) The element already allows three (the clamp
   * above); this only widens what the budget calls "fits", so nothing else on the board moves.
   */
  noteLines?: 1 | 2;
}) {
  /* THE NODE, IN STATE, so the observer follows whether it exists — not a ref read once.
     It was a ref with `[]` deps: the effect ran after the first render, and if the note was not
     there yet (a second source, a value briefly false) `noteRef.current` was null, the effect
     bailed and never ran again. `budget` stayed 0, which `fitReadingLine` reads as "no budget
     yet" and answers with the full line — so R18 silently stopped trimming on that card and
     nothing said so. Measured across the board today: all thirteen reading lines are present at
     the moment this mounts, so no card is affected right now. A mechanism that depends on render
     order is worth repairing before it is. */
  const [noteEl, setNoteEl] = useState<HTMLSpanElement | null>(null);
  /* The card's own width, watched rather than assumed: this board has three columns of different
     ratios, cards are draggable between them, and the whole thing reflows at three breakpoints —
     so there is no constant to put here. Padding is read off the element for the same reason
     (`--cp` is a token and a card may set its own). Starts at 0, which `fitReadingLine` reads as
     "no budget yet" and answers with the full line, so the first paint is never SHORTER than the
     truth; it only ever tightens once measured. */
  const [budget, setBudget] = useState(0);
  useEffect(() => {
    const el = noteEl;
    if (!el || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      const width = el.getBoundingClientRect().width;
      /* The note element already sits INSIDE the card's padding, so its own width is the inner
         width her formula asks for — the padding is subtracted by the layout, not by us. */
      if (width > 0) setBudget(readingLineBudget(width, 0));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [noteEl]);

  return (
    /* NO MARGIN OF ITS OWN. This was `flush ? "mt-0" : "mt-[17px]"`, and `flush` was passed by
      all nine answers on the board — so the 17px branch was the default, the documented
      behaviour, and unreachable. Every card that renders an answer puts it in a flex stack with
      its own gap, which is where the space above it has always come from. A prop that every
      caller must remember to pass is a default that is the wrong way round; a prop that every
      caller does pass is not a prop. */
    <div className={cn("flex flex-col gap-[5px]", className)}>
      <span
        className={cn(
          /* R8: an amount never wraps and never shrinks. `whitespace-nowrap` is the half of
             `truncate` that belongs here; the ellipsis half is what the rule forbids, because an
             answer ending in "…" has lost the digits it exists to show. */
          prose
            ? "font-serif text-[19px] leading-[1.3] [font-weight:400]"
            : "num tabular whitespace-nowrap text-[30px] leading-none",
          tone === "expense"
            ? "text-expense"
            : tone === "income"
              ? "text-income"
              : "text-text-primary",
          valueClassName,
        )}
      >
        {value}
      </span>
      {/* R8: the reading line may still WRAP — up to three lines, then it truncates. The budget
        below drops clauses so it usually does not need to, but the budget works on a character
        average and a first clause can exceed it on its own, so the ceiling stays. Three, because
        a fourth turns an answer into a paragraph, and German and Finnish reach three where Dutch
        reaches two. */}
      {(note !== undefined && note !== null && note !== false) || signal ? (
        <span
          ref={setNoteEl}
          data-reading-line
          className="line-clamp-3 text-pretty text-[11.5px] leading-[1.45] text-text-muted"
        >
          {isClauseList(note) ? (
            /* THE REASON GETS ITS OWN LINE, and this is a defect I introduced with the prepend.
               `fitReadingLine` never measures the first clause but it DOES measure the joined
               string, so the reason's length was charged to the clauses behind it. Terugkerend
               asks for two lines with a comment naming exactly what they are for — at 442px the
               one-line budget shed the year figure and the card printed only its anchor — and a
               lit tile ate them. Recomputed on the board's own column widths, the
               year-over-year clause was shed at ALL THREE widths whenever the tile was lit, in
               nineteen of twenty-two languages: the card lost its one un-derivable figure exactly
               when it had news. The element is already `line-clamp-3`, so nothing moves. (That
               figure has since left the reading line for a line of its own, #1818; what the extra
               line keeps now is the month behind the item's longer reason.) */
            fitReadingLine(
              signal ? [signal.reason, ...note] : note,
              budget * (signal ? Math.min(3, noteLines + 1) : noteLines),
            )
          ) : signal ? (
            /* The node arm cannot be cut on a clause boundary, so the reason is put in front of
               it whole. A card whose signal is lit and whose note is absent still gets the
               reason — the tile is never alone. */
            <>
              {signal.reason}
              {note !== undefined && note !== null && note !== false ? ` \u00B7 ` : ""}
              {note}
            </>
          ) : (
            note
          )}
        </span>
      ) : null}
    </div>
  );
}

/**
 * THE CARD'S MARK, AND ITS GRIP — one component, because three cards drew it by hand.
 *
 * Her A5: the icon tile IS the drag handle. `CardHeader` consumed the board's listeners and
 * rendered this; three cards hand-roll their heads instead — `forecast`, `category_trend` and
 * `income_trend`, each of which rewrites its own title on hover, which the shared head cannot do
 * — and each drew a plain 27px `<span>`. So those three could not be moved at all: not "the grip
 * is hard to find" but no grip in the tree. The owner found it by pointing at them.
 *
 * Splitting the tile out rather than folding the three heads into `CardHeader`: their reason for
 * being separate is real, and it is the MARK they were missing, not the layout.
 */
export function CardTile({
  icon: Icon,
  iconSize = 13,
  signal,
}: {
  icon: LucideIcon;
  iconSize?: 13 | 14;
  signal?: { kind: "over" | "attention"; reason: string };
}) {
  /* The board provides these; a card outside the board reads `null`. Reading them here rather
     than taking them as props keeps every card in between from forwarding something it has no
     business knowing about. */
  const handle = useDragHandle();
  const dragHandle = handle?.props;
  const dragLabel = handle?.label;
  // A button when it moves the card, a span when it does not — the same 27px mark either way.
  const Tile = (dragHandle ? "button" : "span") as "button";
  return (
    <Tile
      {...(dragHandle ?? {})}
      aria-label={dragHandle ? dragLabel : undefined}
      className={cn(
        /* 27 on EVERY card. waarden.json gives the full-width card a 25px tile, and her
           own ijkpunt draws 27 on all twelve — measured, both themes. Reported to her; the
           ijkpunt wins (R0). */
        "relative grid h-[27px] w-[27px] place-items-center rounded-[9px] flex-shrink-0",
        // R16's signal is a FILLED tile, not a tinted one: her markup is
        // `background:var(--neg);color:var(--neg-bg)` — the full colour as the ground with
        // the soft tone as the ink, inverted from the resting tile. That inversion is the
        // whole point. A tinted tile is a shade of the quiet one and reads as decoration;
        // a filled tile is the only thing on the board wearing a colour, which is what makes
        // four of twelve legible at a glance. Clay if something is past a limit, bronze if
        // something wants attention, and nothing at all if the card is fine.
        // Measured off her tiles: the ground is the TEXT token (#9A4834 / #7A5F16), not the
        // mark token — a filled tile is read as a surface, so it takes the value that was
        // built to carry ink on it. The icon takes the soft tone.
        signal?.kind === "over"
          ? "bg-[color:rgb(var(--c-expense-text))] text-[color:rgb(var(--c-expense-soft))]"
          : signal?.kind === "attention"
            ? "bg-[color:rgb(var(--c-warn-text))] text-[color:rgb(var(--c-warn-soft))]"
            : "bg-bg-elevated text-text-secondary",
        /* Her cursor and her cross-fade. The dots sit under the icon and both fade on hover,
          so the tile says "this moves" without a second control appearing. On touch there is
          no hover, so the icon simply stays — her note, and the reason the dots are an
          enhancement rather than the affordance.
          THE HOVER IS THE CARD'S, NOT THE TILE'S: her selector is `[data-kaart]:hover .t-greep`,
          and the difference is what the reader has to do to find out a card can be moved. On a
          27px tile you have to already suspect it; over the card it simply tells you. The two
          classes below are what the rule in globals.css reaches for. */
        dragHandle && "cursor-grab touch-none active:cursor-grabbing",
      )}
    >
      <Icon
        size={iconSize}
        strokeWidth={stroke16(1.3)}
        className={cn(dragHandle && "tile-ico transition-opacity duration-[var(--t-vinger)]")}
      />
      {dragHandle && (
        <GripVertical
          size={iconSize}
          strokeWidth={stroke16(1.3)}
          aria-hidden
          /* No `opacity-0` here: the two states are owned by globals.css, the same way the
            card menu's are. A utility would sit in Tailwind's utilities layer and beat the
            `.card:hover` rule in the components layer no matter how specific that rule is —
            measured as a grip that stayed invisible while the icon under it faded correctly. */
          className="tile-greep absolute transition-opacity duration-[var(--t-vinger)]"
        />
      )}
      {/* The reason, always in words. A tinted tile with no sentence is a colour the reader
        has to guess at, and a screen reader gets nothing at all. */}
      {/* NO SR-ONLY COPY. It was here because the reason reached nobody else; now `CardAnswer`
        puts the same sentence at the front of the reading line, and gate 19 refuses a lit tile
        whose card does not hand it over. Leaving both made a screen reader hear the sentence
        twice in a row — measured on the running card: "100% uit één bron" from the tile and
        "100% uit één bron · binnengekomen in juni 2026" immediately after. One place, and it is
        the one everybody reads. */}
    </Tile>
  );
}

export function CardHeader({
  icon: Icon,
  title,
  subtitle,
  subtitleIsProse,
  badge,
  signal,
  action,
  menuAction,
  actionIsIndicator,
  headingLevel = 3,
  iconSize = 13,
  className,
}: CardHeaderProps) {
  const Heading = (headingLevel === 2 ? "h2" : "h3") as "h2" | "h3";
  return (
    <div
      className={cn(
        "flex justify-between gap-3",
        subtitleIsProse ? "items-start" : "items-center",
        className,
      )}
    >
      <div
        className={cn("flex gap-[10px] min-w-0", subtitleIsProse ? "items-start" : "items-center")}
      >
        <CardTile icon={Icon} iconSize={iconSize} signal={signal} />
        <div className="min-w-0">
          <div className="flex items-center gap-2 min-w-0">
            {/* R8: a card title truncates — one line, ellipsis, and the full string in `title`
              so the cut is recoverable. It may not wrap: a two-line head pushes the answer down
              and the card is no longer the height its neighbours expect. */}
            <Heading
              title={title}
              className="font-serif text-[17px] leading-[1.2] text-text-primary truncate [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]"
            >
              {title}
            </Heading>
            {badge}
          </div>
          {/* R17: the subtitle is DETAIL, on every card. Her test — would you read this out if
            someone asked how things stand — a subtitle never survives: it qualifies the title
            rather than answering anything. Her own markup carries `data-detail` on all of them.
            The card's title, answer and one shape stay; this goes with the row lists. */}
          {subtitle && (
            <CardDetail
              className={cn(
                "mt-[2px] text-text-muted",
                subtitleIsProse
                  ? "text-[11.5px] leading-[1.45]"
                  : /* leading-[normal], not 1.3: her subtitle sets no line-height at all, so it
                     takes Inter's own 1.21 and sits 1px tighter under the title. Fifteen cards
                     × 1px is not nothing — it is where a column's cards stop lining up. */
                    "text-[11.5px] leading-[normal] truncate",
              )}
            >
              {subtitle}
            </CardDetail>
          )}
        </div>
      </div>
      {/* THE RIGHT-HAND ROW — `[own control] [menu]`, gap 4, the menu always outermost.
        THE MENU'S PLACE IS ALWAYS RESERVED, even while the ⋯ is invisible, so revealing it on
        hover moves nothing. That is the whole reason the slot is a fixed 24px box rather than
        the button's own width: the button is `opacity: 0` at rest, and an `opacity` that also
        changed the layout would make every card head twitch under a moving pointer.
        The cost is 28px (24 + the gap) taken off the title's width on every card. Her ruling:
        a title that no longer fits in that is a title to shorten, not a reason to move the menu.
        R8 already truncates it. */}
      {actionIsIndicator && action ? (
        /* CASE 2 — one place, two occupants. The indicator and the ⋯ are stacked in a 24px box
           and swap on hover over `--t-vinger`; because they share the box, nothing is reserved
           and nothing shifts. The indicator keeps `aria-hidden` from whoever passed it, and the
           menu keeps its own name, so a screen reader is unaffected by the swap. */
        <div className="relative grid h-[24px] w-[24px] flex-none place-items-center">
          <span className="col-start-1 row-start-1 transition-opacity duration-[var(--t-kaart)] group-hover/card:opacity-0">
            {action}
          </span>
          <span className="col-start-1 row-start-1 opacity-0 transition-opacity duration-[var(--t-kaart)] group-hover/card:opacity-100">
            <BoardCardMenu onOwnAction={menuAction} />
          </span>
        </div>
      ) : (
        <div className="flex flex-none items-center gap-[4px]">
          {action}
          <div className="h-[24px] w-[24px] flex-none">
            <BoardCardMenu onOwnAction={menuAction} />
          </div>
        </div>
      )}
    </div>
  );
}
