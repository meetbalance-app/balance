"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";

import { BudgetsOpenMonthLine } from "@/components/budgets/budgets-open-month-line";
import { DateInput } from "@/components/ui/date-input";
import { PageHead } from "@/components/ui/page-head";
import { monthKeyOf, type MonthStanding } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { useT } from "@/lib/i18n/context";

/**
 * The head of the Budgets screen: it is the app's head, on the app's terms.
 *
 * THE OWNER RULED THIS ON 8 SEPTEMBER and it overrides the delivery: "de kop van budgets moet wel
 * precies zo zijn als de koppen van bijvoorbeeld reports of help. wat betreft opmaak, plaatsing
 * etc. alles uniform." Her §2 draws the title at 40px and a bespoke `‹ september 2026 ›` shell;
 * `PageHead` is 34. So this renders `PageHead`. Her 17px subhead survives, for a reason that is not
 * the ruling — see the note on it below.
 *
 * IT WAS A REAL QUESTION, WHICH IS WHY IT WENT OUT AS ONE. Her 40px IS a rung of R23's ladder and
 * `PageHead`'s 34 is not — the ladder gate carries that as a parked deviation. So the delivery was
 * not careless; it was the more regular of the two numbers. But `PageHead` exists for one reason,
 * stated in its own head: so that Help, Reports and the dashboard cannot drift apart. A fourth
 * screen with a size of its own is what would hollow that out, and the owner is the one who
 * decides that trade. The question is withdrawn, the measurement in it still stands.
 *
 * THE ACTION SLOT HOLDS THE PICKER AND THE HELP LINK, which is one group and not two actions.
 * `PageHead` takes "one control or one status line, never both — her words", and the reading that
 * matters is what that sentence forbids: a live status standing beside a control, so that the head
 * becomes a second toolbar. Her §2 names both here — "rechts: maandkiezer ‹ [kalender] september
 * 2026 › en de link Help" — and her drawing puts them in one 8px flex row. A spec and a drawing
 * that agree with each other outrank an inference from a rule written for another screen's head.
 *
 * IT IS STILL A TENSION AND IT IS FILED AS ONE. Reports and Help each put a single element there,
 * so this head is the first with two; if she would rather the Help mark sat somewhere else on the
 * screen, that is a line to move and nothing else. Until this went in, the mark lived on the old
 * board's card — and that card is gone, so leaving it out would have taken the only screen-level
 * way into `budgets-and-envelopes` with it (`day-one-links.test.tsx` measures exactly that).
 *
 * AND THE PICKER IS THE APP'S PICKER, not a lookalike — the owner's second ruling: "ook de datum
 * pickers moeten de standaard datum pickers zijn van Balance [...] ik bedoel zelfde design
 * language. misschien wel andere functionaliteit." `DateInput mode="month"` is that picker, and
 * the board twenty lines below already uses it. Same design language here is not "resembles" but
 * "is the same component", which is the only version of that rule nothing can drift away from.
 */
/**
 * One month along a `YYYY-MM` key, which is the only arithmetic her paging needs.
 *
 * Written on the STRING rather than through a `Date`: a month key has no day and no zone, and the
 * moment one is invented to add a month to it, the 31st of a long month and a timezone west of
 * UTC each get a chance to land in the wrong one. `(m - 1 + delta)` counted from zero divides
 * cleanly into years in both directions, including negative remainders.
 */
function shiftMonth(key: string, delta: number): string {
  const [y, m] = key.split("-").map(Number);
  const zero = (y ?? 0) * 12 + ((m ?? 1) - 1) + delta;
  return `${Math.floor(zero / 12)}-${String((zero % 12) + 1).padStart(2, "0")}`;
}

export function BudgetsHeader({
  monthKey,
  onMonthChange,
  standing,
  envelopeCount,
  firstMonth,
}: {
  monthKey: string;
  onMonthChange: (next: string) => void;
  /** Resolved once by the screen, so the kicker and the gauges cannot disagree about the month. */
  standing: MonthStanding;
  envelopeCount: number;
  /**
   * The earliest month this installation has anything in — a transaction or a budgeted envelope.
   *
   * IT IS WHERE `‹` GOES OUT, her §9: *"De kiezer bladert terug tot de eerste maand met een
   * transactie of een begroting, en niet verder."* Null while the board is still answering, and
   * then the picker simply pages as far back as it always did rather than guessing a floor —
   * a limit invented from an empty response would lock a reader out of their own history.
   */
  firstMonth: string | null;
}) {
  const t = useT();

  /* THE MONTH READS IN THE READER'S OWN LANGUAGE AND ITS OWN CASE. Dutch writes "september 2026"
     in lower case and English writes "September 2026"; `Intl` already knows that, and hard-coding
     either one is how a label ends up shouting in one language and whispering in the other. */
  const monthLabel = new Intl.DateTimeFormat(getActiveBcp47(), {
    month: "long",
    year: "numeric",
  }).format(new Date(Number(monthKey.slice(0, 4)), Number(monthKey.slice(5, 7)) - 1, 1));

  /* THE MONTH THE READER CAME FROM, taken from the installation's day rather than from `standing`:
     the standing says WHICH of the three states this month is in, and this needs the running
     month's own key. */
  const currentMonthKey = monthKeyOf(installationToday());
  const currentMonthName = new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(
    new Date(Number(currentMonthKey.slice(0, 4)), Number(currentMonthKey.slice(5, 7)) - 1, 1),
  );

  const kicker = [
    monthLabel,
    kickerClause(standing, t),
    t("budgets.kicker.envelopes", { count: envelopeCount }),
  ]
    .filter(Boolean)
    .join(" · ");

  /* ONE BOX AROUND THE HEAD AND ITS SENTENCE, and without it the sentence sat 28px too low.
     `budgets-screen.tsx` lays the whole screen out on `space-y-6 sm:space-y-7`, which is the gap
     BETWEEN cards. This component returned a fragment, so the head and the lede arrived as two
     separate children of that stack and took a card's worth of air between them — measured on
     :3010 at 1440: 28px here against 0 on the Help screen, whose head and lede sit in one box.
     Everything else about the two heads already matched to the pixel (eyebrow at y=97, title at
     y=116, both 34px Newsreader), which is what made the one difference so visible.
     `PageHead` already carries `pb-[24px]`; that IS the separation, and a second one on top of it
     is the whole defect. */
  return (
    <div>
      <PageHead
        eyebrow={kicker}
        title={t("settingsEnvelopes.navTitle")}
        action={
          <div className="flex items-center gap-[8px]">
            {/* HER MONTH PICKER, §2 of BEGROTINGEN.md, and it is a drawing rather than a
              description: `‹ [kalender] september 2026 ›` — *"(36px hoog, één schil)"*, and
              *"de maandkiezer bladert één maand per klik"*. What stood here was the bare
              `DateInput`: the right height and the right glyph, but no way to page, so the only
              route to last month was opening the calendar and picking it. Her two chevrons are
              the control, and the calendar behind the month name stays for a jump further back.

              ONE SHELL means the border, the ground and the radius belong to this wrapper, and
              the field inside it gives up its own — `border-0 bg-transparent` are utilities and
              `input-base` is a component class, so the layer order settles that without an
              `!important`. Three buttons in one box, 36px tall, exactly as the other two page-head
              controls.

              `‹` STOPS AT THE FIRST MONTH THAT HAS ANYTHING, which is her line too: *"de kiezer
              bladert terug tot de eerste maand met een transactie of een begroting en niet
              verder; daar is `‹` uit."* `firstMonth` is that month, and the same bound already
              feeds the calendar's `min`. */}
            <div className="head-control inline-flex items-center overflow-hidden rounded-pill border border-border bg-bg-surface">
              <button
                type="button"
                onClick={() => onMonthChange(shiftMonth(monthKey, -1))}
                disabled={firstMonth != null && monthKey <= firstMonth}
                aria-label={t("budgets.picker.previousMonth")}
                className="grid h-full w-[30px] flex-none place-items-center border-r border-border-soft text-text-muted transition-colors hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
              >
                <ChevronLeft size={13} strokeWidth={2} />
              </button>
              <DateInput
                className="head-control border-0 bg-transparent px-1 min-w-[120px]"
                mode="month"
                value={monthKey}
                onChange={onMonthChange}
                min={firstMonth ?? undefined}
                aria-label={t("settingsEnvelopes.month")}
              />
              <button
                type="button"
                onClick={() => onMonthChange(shiftMonth(monthKey, 1))}
                aria-label={t("budgets.picker.nextMonth")}
                className="grid h-full w-[30px] flex-none place-items-center border-l border-border-soft text-text-muted transition-colors hover:text-text-primary"
              >
                <ChevronRight size={13} strokeWidth={2} />
              </button>
              {/* HER FOURTH SEGMENT — `ANTWOORD-maandkiezer-chipsbalk-placeholder` of 12 September
                2026, and it replaces the loose text button that stood beside this shell:
                *"wat vervalt: de losse tekstknop `Naar september` naast de kiezer."*

                Her drawing, to the value: *"achter ›, binnen dezelfde schil, met een haarlijn
                --c-border-soft ertussen … stip 6px in --c-text-primary + het woord september, 13px
                --c-text-secondary, padding 0 13px, grond --c-bg-tint"*, and *"alleen buiten de
                lopende maand; daarop valt het segment weg en is de pil weer ‹ september 2026 ›"*.

                THE WORD IS THE MONTH AND NOTHING ELSE. It read "Naar september", which is the
                label of a button standing on its own; inside the shell the segment IS the jump, so
                the verb is the shape rather than a word. The owner asked for exactly that.

                THE DOT IS NOT DECORATION — her R11: *"de stip zegt hier ben je normaal, het woord
                zegt waar dat is — kleur draagt nooit alleen."* */}
              {standing.state !== "current" && (
                <button
                  type="button"
                  onClick={() => onMonthChange(currentMonthKey)}
                  aria-label={t("budgets.picker.toCurrent", { month: currentMonthName })}
                  className="flex h-full flex-none items-center gap-[7px] whitespace-nowrap border-l border-border-soft bg-bg-tint px-[13px] text-[13px] text-text-secondary transition-colors hover:text-text-primary"
                >
                  <span
                    aria-hidden="true"
                    className="h-[6px] w-[6px] flex-none rounded-full bg-[color:rgb(var(--c-text-primary))]"
                  />
                  {currentMonthName}
                </button>
              )}
            </div>
          </div>
        }
      />
      {/* THE ONE LINE THAT MAY STAND UNDER THIS HEAD, and it is a state rather than a sentence: the
        oldest past month whose envelopes are still open, with what waiting costs (#409, her ruling of
        20 September 2026). It renders nothing at all in the ordinary case, which is why it lives here
        and not in the paragraph the owner struck below. */}
      <BudgetsOpenMonthLine />
      {/* NO SENTENCE AND NO LINK UNDER THIS HEAD — the owner, 12 September 2026: *"de Help
        bovenin bij enveloppen mag weg."* Once the sub-text was struck the paragraph held a single
        word, "Help", floating between the head and the first card, and a lone link in a
        62-character measure reads as a paragraph that failed to load.
        THE ROUTE INTO THE HELP PAGE IS NOT LOST, which #489 requires and `day-one-links.test.tsx`
        enforces: it moved to the envelope board's own `<h2>`, beside the word "Enveloppen", which
        is where a reader asking what an envelope IS happens to be looking. */}
    </div>
  );
}

/**
 * The middle clause of the kicker.
 *
 * A PAST MONTH SAYS `voorbij` AND NOTHING ELSE — her section 2, and the word *afgesloten* appears
 * nowhere on this screen any more. It used to print the day the month was closed, and to drop the
 * clause entirely where no close had happened: rollover came from the close rather than from the
 * turn of the month, so "a month that has gone by" and "a month that was closed" were different
 * facts. Since B2 the balance runs on its own and nothing closes, so they are the same fact and it
 * has one word.
 */
function kickerClause(
  standing: MonthStanding,
  t: (key: string, vars?: Record<string, string | number>) => string,
): string {
  if (standing.state === "future") return t("budgets.kicker.assignedAhead");
  if (standing.state === "past") return t("budgets.kicker.past");
  return standing.fresh
    ? t("budgets.kicker.newMonth")
    : t("budgets.kicker.dayOf", { day: standing.day, days: standing.days });
}
