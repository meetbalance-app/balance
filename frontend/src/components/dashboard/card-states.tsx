"use client";

import { useT } from "@/lib/i18n/context";
import { HelpLink } from "@/components/help/help-link";
import { useMarkCardEmpty } from "@/hooks/use-rest-mode";
import { KNOWN_LIMIT_BY_ID, type KnownLimitId } from "./known-limits";
import { CardDetail } from "@/components/ui/card-detail";
import { cn, formatDateTime, formatEur, formatTimeOfDay } from "@/lib/utils";
import { instantIsoDate, todayIso } from "@/lib/dates";

/**
 * A NULL POINT STILL OCCUPIES A DATE. That is not the same as not being there, and the difference
 * decides what every surface below does with a hole.
 *
 * It came out of a comment that had drifted from its own code: a series builder said "a live point
 * that could not be converted is not appended at all", while the test beside it asked `is None` for
 * a refusal that arrives as `NaN`. The point WAS appended, shipped as a bare null, and the reader
 * saw a date with nothing on it. Both readings are defensible and they are different pictures:
 *
 *   - NOT THERE — the day is outside what we can speak about. No slot on the axis, and the
 *     surrounding points sit next to each other.
 *   - THERE AND WITHHELD — the day exists, we measured it, and the answer cannot be converted.
 *     The slot stays, and the line BREAKS across it rather than closing over it.
 *
 * The second is what a withheld figure is, and closing the line over it draws a slope nobody
 * measured. So: keep the slot, break the line, and skip the nulls when computing the scale — a gap
 * is not a trough, and letting it into a min/max poisons the whole axis.
 *
 * A SUM WITH A HOLE IS A HOLE. Anything derived from a withheld figure is withheld too; a card may
 * never print three numbers that no longer add up, because an identity that does not hold reads as
 * a fault in the app rather than as a missing measurement.
 *
 * A READING THAT ASSERTS A COMPARISON DISAPPEARS WHEN EITHER SIDE IS MISSING. Not a carve-out for
 * one card — it holds for every interpretation line on the board: "you paid in more than you
 * grew", "up 4% on last month", "the market did the work", "above your average". Each states a
 * DIRECTION, and a direction needs two measured ends.
 *
 * The trap is that the guard reads as if it already handles this. `null < 0` is False, so a
 * `x < 0 ? "fell" : "rose"` silently takes the second branch and states it about a dash — the
 * sentence is not merely wrong, it is confidently wrong about a figure that is visibly absent
 * three lines above. And an assertion is worse than a wrong number: a reader can recompute a
 * number, but there is nothing to check a claim against.
 *
 * So: no sentence, not a hedged one. Removing the line is the answer; "we could not compare" is a
 * second empty state where the em-dash has already said it.
 *
 * A REASON ONLY IF WE HAVE ONE. `CardUnconverted` names the currencies from the server's own
 * `unconvertible_currencies`. When that is not loaded the card shows the em-dash with NOTHING
 * beside it — never a generic sentence and never a guess. An empty state that names the wrong
 * cause is worse than one that explains nothing.
 */

/**
 * The EMPTY state — `kaarttoestanden.md` §1.
 *
 * One line saying WHEN something will appear, and at most one action if the reader can hurry it
 * along. Never a € 0,00 in 30px: zero is a measurement and empty is an absence, and the two may
 * not look the same. No illustration, no exclamation mark, and the card simply gets shorter
 * rather than padding itself out to the height it would have had with data.
 *
 * The copy tells the MECHANISM, not the absence — "they appear here automatically as soon as
 * there are two comparable charges", not "nothing found".
 */
export function CardEmpty({
  children,
  action,
  className,
  section = false,
}: {
  children: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
  /** This empty is one SECTION of a card that has data (a tab with no rows, a chart slot waiting
   *  for its second point) — it must not make the card start compact (#764). */
  section?: boolean;
}) {
  /* HER FORM (3) FOR #764: a card that has nothing draws its compact geometry until it has data.
     Announced from here rather than from fifteen card files, because this component IS the
     empty state; the board listens (`dashboard-masonry-board.tsx`) and the band does not. */
  useMarkCardEmpty(!section);
  return (
    <div className={cn("flex flex-col items-start gap-[10px]", className)}>
      {/* 1.45, the same leading the reading line uses. This said 1.55 for the same 11.5px measure,
        and two numbers for one thing is one of them being wrong — 1.45 is the one the board
        repeats. */}
      <p className="text-[11.5px] leading-[1.45] text-text-muted">{children}</p>
      {action}
    </div>
  );
}

/**
 * The LOADING state — `kaarttoestanden.md` §2. Gate it with `useSkeletonGate`.
 *
 * Bars on the REAL measures: 26px for the answer, 11px for a text line. At most two row bars
 * however many rows the card will end up with — ten skeleton rows make the empty state look
 * full, which is a promise the data may not keep. No spinner and no percentage: a spinner says
 * "something is happening" where a skeleton says "this is what is coming".
 */
export function CardSkeleton({
  avatars = false,
  className,
}: {
  /** Rows that arrive with a merchant mark beside them — her third bar, 24px and round. */
  avatars?: boolean;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-[13px]", className)} aria-hidden>
      <div className="skeleton h-[26px] w-[52%]" />
      <div className="skeleton h-[11px] w-[74%]" />
      {/* TWO, and no way to ask for more. It took a `rows` prop and then capped it at two, so a
        card could ask for five, get two, and read that as a broken skeleton. The rule is right and
        stays — ten skeleton rows make an empty state look full, which is a promise the data may
        not keep — but a number nobody may choose does not need to be a parameter. All nine call
        sites passed 2. */}
      {Array.from({ length: 2 }, (_, i) =>
        avatars ? (
          /* Her `balken` list has THREE measures, not two: 26 for the answer, 11 for a text
             line and 24 for an avatar. A card whose rows carry merchant marks drew three
             flat bars, so the skeleton stopped describing the shape that was coming. */
          <div key={i} className="flex items-center gap-[10px]">
            <div className="skeleton h-[24px] w-[24px] flex-none rounded-full" />
            <div className="skeleton h-[11px]" style={{ width: `${88 - i * 14}%` }} />
          </div>
        ) : (
          <div key={i} className="skeleton h-[11px]" style={{ width: `${88 - i * 14}%` }} />
        ),
      )}
    </div>
  );
}

/**
 * The figures a failed refresh left standing (#2087, the owner's decision of 6 October 2026).
 *
 * The card keeps what it holds when a refresh fails (`useStaleFallback`); its error state is for a
 * card with nothing to show yet. A card wearing a healthy one's face over figures that could not
 * be refreshed would be worse than the error state, so this line says so.
 *
 * One line, in the muted ink, with the retry beside it. It does NOT dim the card: the figures are
 * still the best the card has. What marks them is the sentence, which carries the one fact that
 * decides whether they can still be used — WHEN they were last brought up to date.
 */
export function CardStale({
  lastSuccessAt,
  onRetry,
  className,
}: {
  /** `dataUpdatedAt` from the query — when these figures last came back true. */
  lastSuccessAt?: number | null;
  onRetry?: () => void;
  className?: string;
}) {
  const t = useT();
  return (
    <p
      className={cn(
        "flex flex-wrap items-baseline gap-x-[6px] gap-y-[2px] text-[11.5px] leading-[1.5] text-text-muted",
        className,
      )}
    >
      <span>
        {lastSuccessAt
          ? t("common.staleSince", {
              time:
                instantIsoDate(new Date(lastSuccessAt)) === todayIso()
                  ? formatTimeOfDay(lastSuccessAt)
                  : formatDateTime(lastSuccessAt),
            })
          : t("common.staleUnknown")}
      </span>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="underline decoration-dotted underline-offset-2 transition-colors hover:text-text-secondary"
        >
          {t("common.retry")}
        </button>
      )}
    </p>
  );
}

/**
 * WHY this total shows a dash — her rule of 13 August.
 *
 * A conversion without a rate is not calculable, so the server withholds the figure and every
 * formatter prints `NOT_MEASURED`. That is right, and on its own it is a riddle: "a dash on a
 * total with no reason is a puzzle; 'rate for CHF unknown' is a message."
 *
 * PERMANENT, and that is what separates it from waiting. The rates ARE here; this currency is not
 * among them, and no amount of waiting changes that. Rates still on their way is a card that has
 * not finished — that goes through `useFxReady` into the skeleton gate, and at 83 ms it never
 * reaches the 200 ms threshold at all.
 */
export function CardUnconverted({ codes, className }: { codes: string[]; className?: string }) {
  const t = useT();
  if (codes.length === 0) return null;
  return (
    <p className={cn("text-[11.5px] leading-[1.5] text-text-muted", className)}>
      {t("common.rateUnknown", { codes: codes.join(", ") })}
    </p>
  );
}

/**
 * A figure the app KNOWS is incomplete, saying so beside itself (#550).
 *
 * SAME FORM AS ITS NEIGHBOUR ABOVE, on purpose. `CardUnconverted` exists because "a dash on a
 * total with no reason is a puzzle; 'rate for CHF unknown' is a message" — her rule of 13 August.
 * This is that rule applied one step further out: a number that IS printed, and that a documented
 * limitation makes wrong. The app has always known; only the help said so, and the help was
 * reachable from nowhere.
 *
 * SO IT CARRIES THE WAY TO THE ANSWER, which is the half a warning on its own would miss. One
 * clause states the limit, and the link goes to the page — or the paragraph — that explains it.
 *
 * The text and the destination both come from `KNOWN_LIMITS`, never from the call site: four
 * surfaces wording the same limitation four ways is the defect this replaces, not a style choice.
 */
export function CardCaveat({ limit, className }: { limit: KnownLimitId; className?: string }) {
  const t = useT();
  const { key, page, section } = KNOWN_LIMIT_BY_ID[limit];
  return (
    <p
      className={cn(
        "flex flex-wrap items-baseline gap-x-[6px] text-[11.5px] leading-[1.5] text-text-muted",
        className,
      )}
    >
      <span>{t(key)}</span>
      <HelpLink page={page} section={section} />
    </p>
  );
}

/**
 * HER F13 LINE ON A CARD — her answer B3 of 24 September 2026 (`formatters.md` § F13).
 *
 * "Staat er op een oppervlak een streep, dan staat onderaan dat oppervlak één keer" — once per
 * card, never per cell, and gone the moment the card prints no dash. The report builder has carried
 * the same line under its blocks since 12 September; this is its key, in the type of the card notes
 * above. The zero is formatted, not typed, because "€ 0,00" is spelled differently in twenty-two
 * languages.
 *
 * The caller says WHERE its dashes are, read off the same values that make it print them:
 * `answer` for a dash that stays at rest, `detail` for one that leaves with R17's detail. A card
 * whose only dashes are detail loses the line at rest with them — a legend beside no mark explains
 * nothing.
 */
export function CardDashLegend({ answer, detail }: { answer: boolean; detail: boolean }) {
  const t = useT();
  if (!answer && !detail) return null;
  const line = (
    <p data-dash-legend className="text-[11.5px] leading-[1.5] text-text-muted">
      {t("reports.builderUi.paper.dashLegend", { zero: formatEur(0, "exact") })}
    </p>
  );
  return answer ? line : <CardDetail>{line}</CardDetail>;
}
