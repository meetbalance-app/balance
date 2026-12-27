"use client";

import { cn } from "@/lib/utils";
import { CardHeader } from "@/components/ui/card-header";
import {
  HandUpAction,
  HandUpHelp,
  useSettingsChrome,
  type SettingsTopicState,
} from "./settings-chrome";
import type { LucideIcon } from "lucide-react";

export function SectionCard({
  icon: Icon,
  title,
  description,
  children,
  action,
  help,
  bare,
}: {
  icon: LucideIcon;
  title: string;
  description?: string;
  children: React.ReactNode;
  action?: React.ReactNode;
  /**
   * The topic's help mark, and it travels SEPARATELY from the action — her answer 124 of 17
   * September 2026. On a topic route it lands directly behind the intro sentence, 8px after it,
   * rather than at the right-hand end of the band where the action and the state already stand.
   * Off a topic route there is no band, and it keeps its place in the card head.
   */
  help?: React.ReactNode;
  /**
   * The section draws its OWN cards, so on a topic route it gets no wrapper at all. Enable
   * Banking is the first: the design puts the three fields in one card, the key test in a tinted
   * one below it, and Save outside both. A single `.card` around the lot cannot express that.
   * Ignored off a topic route, where the old single page still needs one card per section.
   */
  bare?: boolean;
}) {
  /* On a topic route the PAGE head carries this title, so the card's own head would say it twice
     — once at 34px and once at 17px. The section itself has no opinion about that; the route
     does, and says so through the chrome context. The action slot travels up rather than
     disappearing with the head. */
  const { headless } = useSettingsChrome();

  if (headless && bare)
    return (
      <>
        <HandUpAction>{action}</HandUpAction>
        {/* Two hand-ups and two destinations: the action to the right of the band, the mark
          behind the sentence — her answer 124. */}
        <HandUpHelp>{help}</HandUpHelp>
        {children}
      </>
    );

  /* ON A TOPIC ROUTE THIS CARD IS A SHELL, so the intro band can reach its edges. The card's own
     padding moves one level in — `var(--cp)` is the same declaration `.card` makes, read from the
     same token, so the content keeps the exact padding it had while the band sits flush against
     the border and the 14px corners clip it. `overflow-hidden` is what makes the tint follow
     those corners instead of squaring them off. */
  if (headless)
    return (
      <section className="card overflow-hidden p-0">
        <SettingsIntroBand />
        <div className="p-[var(--cp)]">
          <HandUpAction>{action}</HandUpAction>
          <HandUpHelp>{help}</HandUpHelp>
          {children}
        </div>
      </section>
    );

  /* OFF A TOPIC ROUTE THERE IS NO BAND TO PORTAL INTO, so the help mark keeps the place it had
     before her answer 124 of 17 September 2026: the 24px box on the right of the card head, next
     to whatever control the section puts there. The old single page and a section rendered on
     its own in a test are both this branch, and both still carry the anchor. */
  const headSlot = help ? (
    <span className="flex items-center gap-2">
      {action}
      {help}
    </span>
  ) : (
    action
  );

  return (
    <section className="card">
      {/* One head across the app. All 29 settings sections come through here, so the card
        anatomy reaches them from a single edit: a 27px tile on --c-bg-elevated with a 14px
        icon, a serif 17px title, and the description as the 12px reading line. */}
      <CardHeader
        className="mb-4"
        headingLevel={2}
        icon={Icon}
        title={title}
        subtitle={description}
        subtitleIsProse
        action={headSlot}
      />
      {children}
    </section>
  );
}

/**
 * THE CARD'S OPENING SENTENCE — her panel 28c, which overtakes the band of panel 27.
 *
 * SHE CALLS THIS `CardIntro`. It keeps the name it was born with because renaming it would mean
 * editing `sections/assets-and-investments.tsx`, which is on the money guard and costs a
 * maintainer-run apply script — a price worth paying for a fix and not for a noun.
 *
 * WHAT CHANGED, AND WHY THE FIRST SHAPE FAILED. Panel 27 put the sentence in a tinted strip with
 * a hairline under it, 13px sans in the reading ink. Each of those is defensible alone; together
 * they are the exact anatomy of a TABLE HEADER, which is the first thing an eye files as chrome
 * and skips. Her words: the tint puts it *behind* the card instead of in it, and the hairline is
 * the same line that separates the rows, so it reads as a row. The place was right; the disguise
 * had to go.
 *
 * So: no ground of its own, Newsreader on the card, and a separator one step stronger than the
 * row rule (`--c-border` against `--c-border-soft`) so it divides rather than joins.
 *
 * 19px AND NOT HER 18. R23's ladder runs 17 · 19 with nothing between them, and her own prompt
 * settles the tie: where a drawn value differs from the token, the token wins. 19 rather than 17
 * because THE SAME SENTENCE already renders at 19 on the wide topic, which has no card to
 * put it in — so one sentence is one size across all twenty.
 *
 * ONE LINE IS NOW A LOCK RATHER THAN A RULE — `truncate` is `nowrap` + `ellipsis`, and the
 * `min-w-0` beside it is the half that gets forgotten: without it a long sentence pushes the
 * state column off the card instead of clipping itself. Her budget is 87 characters at 18px in
 * the 712px the sentence keeps once the state column takes its 180 and the gap its 24 — and 83
 * characters in the 680px left on a topic whose help mark now sits behind the sentence (her
 * answer 124, counted by her: 24 for the box and 8 for the gap, against a longest sentence of
 * 653). German and Polish run ~30% longer and will clip. That is deliberate: an ellipsis can be
 * seen, a silently opened second line cannot.
 *
 * WHY 680 IS NOT A NUMBER IN THIS FILE: the sentence and the mark are one shrinking group, so
 * the budget is whatever the row leaves them. Writing it down would be a second source of truth
 * for a width the layout already computes.
 *
 * ONLY THE FIRST CARD CARRIES IT. That is structural rather than counted: `SectionCard` is
 * rendered exactly once per topic — it IS the section's wrapper — so on the fifteen topics whose
 * first card comes from here, drawing it here draws it once. The `bare` sections place it
 * themselves, because they draw their own cards and only they know which one is first.
 */
export function SettingsIntroBand({ divided }: { divided?: boolean }) {
  const { intro, hostRef, helpHostRef, topicState, stateWordSpacing } = useSettingsChrome();
  if (!intro) return null;
  return (
    <div
      data-intro-band
      className={cn(
        "flex items-start justify-between gap-6 px-[var(--cp-x)] pb-[17px] pt-[20px]",
        // A parent that already draws a rule between its children must not get a second one.
        !divided && "border-b border-border",
      )}
    >
      {/* THE SENTENCE AND THE HELP MARK ARE ONE GROUP — her answer 124 of 17 September 2026. The
        book goes directly behind the sentence with 8px between them, and NOT at the right-hand
        end of this row: the action and the state stand there already, and the mark would have
        been the fourth thing on one line.

        THIS IS NOT THE WRAPPER THE NOTE BELOW REFUSES. That one would have held the action and
        the state and been a flex ITEM even while empty, spending the row's 24px gap on nothing.
        This one always holds the sentence, so it is never empty, and the 8px is its own.

        WHAT IT COSTS, counted by her: the sentence keeps 680px instead of 712 on a topic that
        carries a mark — 24 for the box, 8 for the gap — which is about 83 characters rather than
        87. The longest sentence in the register measures 653, so it still fits. */}
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <p
          title={intro}
          className="min-w-0 truncate font-serif text-[19px] leading-[1.35] text-text-primary"
        >
          {intro}
        </p>
        {/* `display:contents` again, so a topic with no help page spends no gap here either. */}
        <span ref={helpHostRef} className="contents" />
      </div>
      {/* WHERE A NARROW TOPIC'S ACTION LANDS. The page head's accessory slot holds the search on
        these nineteen topics, and her panel 26 leaves the head with kicker and title only — so
        the sections that hand one up put it on this line, which is the first that belongs to the
        TOPIC rather than to the screen.

        BESIDE THE STATE AND NOT ABOVE IT, which is her open question 3 answered by the build: she
        found no topic where a button and a badge meet, and there are seven. Stacked they are two
        pills in a column and the state starts to look like a second button; side by side the
        action keeps the sentence's line and the state keeps its own column.

        NO WRAPPER AROUND THE TWO, which is her "no gap when there is no state" taken literally. A
        wrapper is a flex ITEM even when it is empty, so the row's 24px gap would be spent on it
        and the sentence would lose 24px of its budget on every topic that hands up neither. The
        host span is `display:contents`, so it is not an item at all — when nothing portals into it
        and there is no state, the row has one child and no gap. */}
      <span ref={hostRef} className="contents" />
      {topicState ? <TopicState state={topicState} wordSpacing={stateWordSpacing ?? null} /> : null}
    </div>
  );
}

/**
 * THE STATE OF THIS TOPIC — her panel 30: a badge or a figure, and one measured line under it.
 *
 * Two shapes and no more. A badge with a line for a condition, a figure with a line where the
 * state is money — the small sister of the uitwerking's 30px answer, on the same ladder. Never a
 * button shape: this is where something stands, not something to press.
 */
function TopicState({
  state,
  wordSpacing,
}: {
  state: SettingsTopicState;
  wordSpacing: string | null;
}) {
  return (
    <div className="flex max-w-[180px] flex-none flex-col items-end gap-[3px] text-right">
      {state.badge ? (
        <span
          className={cn(
            "label-micro rounded-round px-2.5 py-1 font-semibold tracking-[0.09em]",
            state.tone === "error" ? "bg-expense-soft text-expense" : "bg-income-soft text-income",
            /* IN DARK THE GROUND IS THE PLATE AND NOT THE MEANING — her panel 34: "Voor de donkere
              badge is paneel 25 de bron: #2A2721 met inkt erop, nooit een verzadigd vlak." The
              soft grounds are tints of their own hue, which in dark comes out as a saturated
              plate carrying a word in nearly the same colour. `--c-accent-soft` IS her #2A2721
              there (42 39 33), so this names the token rather than the number, and the WORD keeps
              the tone — the distinction stays, the plate stops shouting. */
            "dark:bg-accent-soft",
          )}
        >
          {state.badge}
        </span>
      ) : null}
      {state.value ? (
        <span className="num tabular font-serif text-[19px] leading-none text-text-primary">
          {state.value}
        </span>
      ) : null}
      <span
        className="whitespace-nowrap text-[11.5px] leading-[1.45] text-text-muted"
        style={wordSpacing ? { wordSpacing } : undefined}
      >
        {state.line}
      </span>
    </div>
  );
}

export function Toast({
  kind,
  children,
}: {
  kind: "ok" | "warn" | "error";
  children: React.ReactNode;
}) {
  return (
    <div
      role={kind === "ok" ? undefined : "alert"}
      className={cn(
        kind === "ok" && "text-xs px-3 py-2 rounded-input bg-income-soft text-income",
        kind === "warn" && "text-xs px-3 py-2 rounded-input bg-warn-soft text-warn",
        kind === "error" && "state-error",
      )}
    >
      {children}
    </div>
  );
}
