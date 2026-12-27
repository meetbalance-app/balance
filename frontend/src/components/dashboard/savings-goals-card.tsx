"use client";

import { Target } from "lucide-react";
import { useRouter } from "next/navigation";
import { useDashboardSummary, useSavingsGoals } from "@/hooks/use-api";
import { formatEur, cn, formatMonthLabel, NOT_MEASURED } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { ErrorState } from "@/components/dashboard/error-state";
import {
  CardDashLegend,
  CardEmpty,
  CardSkeleton,
  CardStale,
} from "@/components/dashboard/card-states";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { CardAnswer, CardHeader } from "@/components/ui/card-header";
import { CardDetail } from "@/components/ui/card-detail";
import { useRestMode } from "@/hooks/use-rest-mode";
import { useOpenAccountsPanel } from "./accounts-panel-door";
import { SavingsGoalEditor } from "./savings-goal-editor";
import type { SavingsGoal } from "@/lib/types";

// ── Mini ring ──────────────────────────────────────────────────────────────

/* HER RING, IN PIXELS. She draws a 46px conic disc with a 35px inner circle punched out of it:
   outer 46, band 5.5, hole 35. Ours was an SVG on a 48 viewBox scaled to 46, which paints outer
   43.1, band 4.8, hole 33.5 — the same idea, measurably smaller, and nothing said so because the
   probe reads the 46x46 wrapper and not the shape inside it.
   The viewBox is 46 so a unit IS a pixel and the three numbers are hers directly. */
const R = 20.25;
const SW = 5.5;
const CX = 23;
const CY = 23;
const CIRC = 2 * Math.PI * R;

/**
 * The ring's colour TURNS with the figure — v3.9 W3.
 *
 * It used to be one colour per goal, which said nothing about how far along the goal was; her
 * answer is a continuous arc from warm grey through bronze to sage, mixed in OKLab so the
 * middle does not go muddy. Deliberately NOT a traffic light: 20% saved is not an error, and a
 * red-amber-green ring would call it one. Chroma peaks in the middle at .075 while `--c-warn`
 * sits at .117 and never appears without an icon, so a half-full ring cannot read as a warning.
 *
 * At 100% it stops being a ring and becomes a full disc — an outline you have finished tracing
 * is a shape with nothing left to say.
 *
 * THE PACE TICK IS GONE, and her reason is stronger than the one that put it here.
 *
 * A goal of ours has no start date — only a target date and the months remaining — and those
 * months come out of amount ÷ monthly deposit. Elapsed-of-planned derived from that measures
 * MONEY progress, which is exactly what the arc already shows. The tick would therefore sit on
 * the edge of the fill by construction, on every goal, always: a double-press that looks like
 * information. Her `geenStartdatum` is the honest state, and a bare track is its shape.
 */
export function GoalRing({
  pct,
  label,
  size = 46,
  showPct = true,
}: {
  /** Null when the balance was not measured (#1349): the track alone, and a dash for the figure. */
  pct: number | null;
  /** 46 in a row, 44 on the phone, 22 on the resting line — her three, and the only three. */
  size?: number;
  /** At rest the figure inside the ring is exactly the detail that should have left. Her cell
   * adds a floor: the percentage is legible only from 32px up, so below that it is not drawn
   * even when asked for — a caller that forgets cannot reintroduce an unreadable figure. */
  showPct?: boolean;
  /**
   * Only the resting line passes this. In a row the goal's name is printed beside the ring, so
   * the arc needs no name of its own; standing alone on the rest line it does, and "62%" with
   * nothing attached is the one thing a screen reader could not resolve.
   */
  label?: string;
}) {
  const capped = pct == null ? 0 : Math.min(100, Math.max(0, pct));
  const offset = CIRC * (1 - capped / 100);
  const complete = capped >= 100;
  // Two mixes rather than one three-stop gradient: a stroke takes a colour, not a ramp.
  const stroke =
    capped <= 50
      ? `color-mix(in oklab, rgb(var(--goal-start)), rgb(var(--goal-mid)) ${capped * 2}%)`
      : `color-mix(in oklab, rgb(var(--goal-mid)), rgb(var(--goal-end)) ${(capped - 50) * 2}%)`;

  return (
    <div
      className="relative flex-shrink-0"
      style={{
        width: size,
        height: size,
      }} /* No `title`: her cell is `{bestaat:false, "een meter is geen besturing"}`, and a
                        native tooltip is the browser announcing a control where there is none.
                        The value is already in the accessible name of the strip. */
    >
      <svg width={size} height={size} viewBox="0 0 46 46" aria-hidden="true">
        {complete ? (
          <circle cx={CX} cy={CY} r={R + SW / 2} fill="rgb(var(--goal-end))" />
        ) : (
          <>
            <circle
              cx={CX}
              cy={CY}
              r={R}
              fill="none"
              strokeWidth={SW}
              stroke="rgb(var(--goal-track))"
            />
            <circle
              cx={CX}
              cy={CY}
              r={R}
              fill="none"
              strokeWidth={SW}
              stroke={stroke}
              /* Butt, not round. Her arc is a conic-gradient stop and a conic edge is square;
                a rounded cap adds half a band of ink she does not draw, at both ends. */
              strokeLinecap="butt"
              strokeDasharray={CIRC}
              strokeDashoffset={offset}
              transform={`rotate(-90 ${CX} ${CY})`}
              style={{ transition: "stroke-dashoffset 0.6s ease" }}
            />
          </>
        )}
      </svg>
      {showPct && size >= 32 && (
        <div className="absolute inset-0 flex items-center justify-center">
          <span
            // Her core sets 9px/600 in the BODY face, not the serif. `.num` would put it in
            // Newsreader at --num-weight, which is 28% larger than her mark and in the wrong
            // class for a figure that is a label on a shape rather than an amount.
            className="text-[9px] font-semibold leading-none tabular-nums"
            style={{ color: complete ? "rgb(var(--on-accent))" : "rgb(var(--c-text-secondary))" }}
          >
            {pct == null ? NOT_MEASURED : `${pct}%`}
            {label && <span className="sr-only"> — {label}</span>}
          </span>
        </div>
      )}
      {(!showPct || size < 32) && label && <span className="sr-only">{label}</span>}
    </div>
  );
}

// ── Goal row ───────────────────────────────────────────────────────────────

/* HER POPOVER STANDS UNDER THE ROW, LEFT-ALIGNED WITH THE NAME — her answer A4 of 24 September
   2026. The name starts after the 46px ring and the row's 12px gap, and the row's own box begins
   8px further out than its content because `.row-actionable` widens it: 8 + 46 + 12. */
const EDITOR_ALIGN_OFFSET = 66;

/* The popover's trigger lands on the row's own element (Radix `asChild`), so the row takes the
   trigger's props instead of gaining a wrapper between the list and its rule. */
type GoalRowProps = { goal: SavingsGoal } & React.ComponentPropsWithRef<"div">;

function GoalRow({ goal, ...trigger }: GoalRowProps) {
  const t = useT();
  /* A BALANCE NOT MEASURED IS NOT € 0 (#1349). A goal on an account whose currency has no rate
     comes back with `current_balance` and `progress` null; the ring draws its track alone and
     every figure built on the balance is a dash or left out, never a sum with zero. */
  const pct = goal.progress == null ? null : Math.min(100, Math.round(goal.progress * 100));
  const isComplete = pct != null && pct >= 100;
  /* THREE STATES, NOT TWO. The server answers `true`, `false` or `null`, and `null` means it could
     not measure the pace at all — most often because the goal sits on a synced account, where
     money arriving from your salary writes no balance-adjustment row for the rate to be read from.
     This used to be `on_track === false ? behind : onTrack`, so "we could not tell" rendered as
     "On track": the card asserted the reassuring answer about a goal it knew nothing about, and
     the summary above counted it. A dash is what every other withheld figure in this app shows,
     and it is the honest one — it means NOT MEASURED, never zero and never fine. */
  const isBehind = goal.on_track === false && !isComplete;
  const paceUnknown = goal.on_track == null && !isComplete;

  const remaining = goal.current_balance == null ? null : goal.goal - goal.current_balance;

  return (
    <div
      {...trigger}
      /* NO top padding, 13px under: measured on her row, which is 63px tall against our 97/81/68
         and pitches at 83px against our 93. The ten pixels above the name were doing nothing —
         the space over the first row already comes from the list's own gap, and inside a row a
         top padding just pushes the ring off the name it belongs to. Three rows, thirty pixels. */
      /* AND THE LAST ROW CARRIES NO PADDING. `last:border-0` took the rule away and left the
         13px under it, so the card ended on empty space. Her last row measures 49 against the
         other two at 63 — the difference is exactly that padding. */
      /* THE ROW IS THE WAY IN, her answer A3 of 24 September 2026. At rest it looks as it did;
         under the pointer it takes the pointable row's ground and the hand; from the keyboard it
         is a button in the tab order with the ordinary ring. No pencil and no chevron, so R17
         stays whole. `.row-actionable` widens the box by 8px on each side, which would have
         drawn the rule 16px wider at rest — so the rule moved off the border onto a line inset by
         those same 8px, and the 14px under the content is the old 13 plus the 1px border. */
      role="button"
      tabIndex={0}
      /* A SHORT NAME, her answer of 25 September 2026: what the row does, not all it reads. */
      aria-label={t("savingsGoals.editor.adjust", { account: goal.name })}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          event.currentTarget.click();
        }
      }}
      className="row-actionable relative flex cursor-pointer items-center gap-3 pb-[14px] after:absolute after:inset-x-2 after:bottom-0 after:h-px after:bg-border last:pb-0 last:after:hidden"
    >
      {/* Ring */}
      <GoalRing pct={pct} />

      {/* Content */}
      <div className="flex-1 min-w-0">
        <div className="flex items-start justify-between gap-2">
          {/* THE THREE LINE BOXES ARE STATED, and that is the whole of this row's height.
            Measured against her card: her row is 63px and ours was 74.1 — eleven pixels, all of
            it leading, with the gaps between the lines already identical at 4 and 3. Her file
            sets no line-height on any of them and inherits the font's own `normal`, which paints
            16 / 14 / 13 for these three; Tailwind's preflight gives us 1.5 and `leading-snug`
            1.375, so each line stood 2 to 6px taller than hers. Our faces are remapped, so the
            numbers are hers MEASURED rather than her construction copied. */}
          <span className="truncate text-[13px] font-semibold leading-[16px] text-text-primary">
            {goal.name}
          </span>
          {/* Status badge */}
          {/* HER STATUS IS A WORD, in the quiet ink — no ground, no radius, no second colour.
            "Het tempo is een 2px tick op de baan, NOOIT een kleur": a tinted pill says the same
            thing the ring already says, in a channel the rule reserves for something else. And
            at 100% it says "Bereikt" rather than a checkmark, because a glyph is not a word. */}
          <span className="mt-[1px] flex-none whitespace-nowrap text-[10.5px] leading-[13px] text-text-muted">
            {isComplete ? (
              t("savingsGoals.reached")
            ) : isBehind ? (
              t("savingsGoals.behind")
            ) : paceUnknown ? (
              /* The dash carries no words, so the label a screen reader gets comes from the
                 existing `common.noData` rather than a new string in twenty-two files. */
              <span aria-label={t("common.noData")}>—</span>
            ) : (
              t("savingsGoals.onTrack")
            )}
          </span>
        </div>

        {/* 3, not 4. With the three line boxes stated, her own gaps measure 3 above the amounts
          and 3 above the sub-line; ours were 4 and 4 and put the row two pixels over hers. */}
        <div className="mt-[3px] flex items-baseline gap-1.5 leading-[14px]">
          <span className="num text-[13px] text-text-primary">
            {formatEur(goal.current_balance, "sum")}
          </span>
          {/* The goal stays at 11.5 in the quiet ink: what you HAVE is the figure, what you WANT
            is the ground it is measured against. At the same size the difference between the two
            hangs on the ink alone. */}
          <span className="text-[11.5px] text-text-muted">/ {formatEur(goal.goal, "sum")}</span>
        </div>

        {/* Her sub-line is ONE line at 10.5px in the body face and in a single ink — remaining,
          monthly, month. Ours was four spans at 11.5 in the serif with the date in green, which
          is the pace verdict for the third time on one row. R13 on the date: never 2026-09 in
          the interface. */}
        <div className="mt-[2px] text-[10.5px] leading-[13px] text-text-muted">
          {[
            !isComplete && remaining != null && remaining > 0
              ? t("savingsGoals.remaining", { value: formatEur(remaining, "sum") })
              : null,
            goal.required_monthly != null && !isComplete
              ? t("savingsGoals.required", { value: formatEur(goal.required_monthly, "sum") })
              : null,
            /* Her month is ABBREVIATED here — "sep 2026", not "september 2026". R13 asks for a
               name rather than a digit, and an abbreviation is still a name; at the end of a
               three-clause line the full month is what tips it onto a second row.
               The month says WHAT IT IS (#1537, the owner's decision of 2 October 2026): one bare
               month stood here for the reader's own target and for the pace's estimate, so an
               estimate read as a promise. */
            !isComplete && goal.projected_completion
              ? t("savingsGoals.expectedMonth", {
                  month: formatMonthLabel(goal.projected_completion.slice(0, 7), "short"),
                })
              : !isComplete && goal.target_date
                ? t("savingsGoals.targetMonth", {
                    month: formatMonthLabel(goal.target_date.slice(0, 7), "short"),
                  })
                : null,
            /* A reached goal says by HOW MUCH — her third line on the completed row, and the one
               figure that only exists once a goal is past its target. Ours stopped at the amount
               and the target, which leaves the reader to subtract. */
            isComplete && goal.current_balance != null && goal.current_balance > goal.goal
              ? t("savingsGoals.overGoal", {
                  value: formatEur(goal.current_balance - goal.goal, "sum"),
                })
              : null,
          ]
            .filter(Boolean)
            .join(" \u00B7 ")}
        </div>
      </div>
    </div>
  );
}

// ── Main ──────────────────────────────────────────────────────────────────

export function SavingsGoalsCard() {
  const t = useT();
  const router = useRouter();
  /* A GOAL IS SET ON THE ACCOUNT'S OWN CARD — the accounts tab in settings was removed, not
     moved (ADR-0022), and this button sent the reader to `/settings#accounts`, which since
     then landed on the default topic. The door the notifications use opens the panel where
     the goal lives; off the dashboard there is no door and the dashboard is the answer. */
  const openAccountsPanel = useOpenAccountsPanel();
  const { data, isLoading, isFetching, isError, refetch, dataUpdatedAt } = useSavingsGoals();
  /* Her empty sentence for this card ends on a figure — "Je hebt EUR 24.402 op je rekeningen
     staan" — and that is the half that does the work: a goal gives savings a destination, and a
     destination is only worth naming when there is something to send. The figure is read off the
     summary, which lifts it from the net-worth trace, so this card never sums balances itself
     and can never disagree with the headline about what is on the accounts. */
  const { data: summary } = useDashboardSummary();
  const { rest } = useRestMode();
  const goals = data ?? [];
  /* `isFetching`, NOT `isLoading`. TanStack holds `isLoading` true only while there is nothing
     yet, so `dimmed` — which is `loading AND has figures` — was a term that could never be true
     on this card: the refresh state her table describes ("bij een VERVERS blijven de oude
     cijfers op 60% opacity") was written here, wired here, and unreachable here. A refresh
     redrew the card at full strength with no sign that anything was happening. */
  const { skeleton, dimmed } = useSkeletonGate(isFetching, goals.length > 0);
  const { errored, showStale } = useStaleFallback(isError, goals.length > 0);

  /* One goal not measured makes the total not measured (#1349): the answer prints the dash, and the
     bar that draws the total is left out rather than drawn short. */
  const balances = goals.map((g) => g.current_balance);
  const saved = balances.every((b): b is number => b != null)
    ? balances.reduce((sum, b) => sum + b, 0)
    : null;
  const targeted = goals.reduce((sum, g) => sum + g.goal, 0);
  const reachedCount = goals.filter(
    (g) => g.current_balance != null && g.current_balance >= g.goal,
  ).length;
  // The SAME test the row badge uses, and it has to stay that way — a summary that disagrees with
  // the badges under it is worse than no summary. So this moved with them: `!== false` counted an
  // UNMEASURABLE goal as on track, which is the same absorption the badge did, totalled. A goal
  // whose pace could not be measured is now in neither count, and its row shows a dash saying so.
  const onTrackCount = goals.filter(
    (g) => g.current_balance != null && g.current_balance < g.goal && g.on_track === true,
  ).length;
  /* HER F13 LINE (her answer B3 of 24 September 2026), read off the values that print the dash:
     the answer's total stays at rest; a row's balance, ring or pace badge is detail. The pace test
     is written out again from `GoalRow`'s `paceUnknown` — change the two together, or the line and
     the badge disagree. */
  const rowsPrintDash = goals.some((g) => {
    const pct = g.progress == null ? null : Math.min(100, Math.round(g.progress * 100));
    return g.current_balance == null || pct == null || (g.on_track == null && pct < 100);
  });

  return (
    <section className="card flex flex-col gap-[17px]">
      <CardHeader
        icon={Target}
        title={t("savingsGoals.title")}
        // Her subtitle is a COUNT — "3 doelen" — not a description of what the card does.
        subtitle={
          goals.length > 0 ? t("savingsGoals.subtitleCount", { count: goals.length }) : undefined
        }
        action={
          /* R17: DETAIL. The overflow menu opens the goal editor — an affordance, not part of
            how things stand, and rest is the state you are not editing in. Dropped rather than
            wrapped: the head's action slot is CardHeader's own element, and a CardDetail here
            would put a wrapper inside it — the trap. */
          undefined
        }
      />

      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {errored ? (
        // `dataUpdatedAt` is the query's own — TanStack has kept it all along, so the "last
        // worked at" line needed nothing stored.
        <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
      ) : skeleton ? (
        <CardSkeleton />
      ) : goals.length === 0 ? (
        // EMPTY: no answer block at all — a 30px € 0,00 would read as "you have saved nothing",
        // a measurement, where this is an absence. One line saying what makes a goal appear plus
        // the one action that brings it about. This card used to return null; only the cards that
        // exist solely for certain data (currency exposure, investments) hide themselves.
        //
        // Not while the first load is still under the 200ms skeleton threshold: "no goals yet"
        // states something about data that has not arrived, and it may not flash on its way to
        // the skeleton. The head stands alone for those frames.
        isLoading ? null : (
          <CardEmpty
            action={
              <button
                type="button"
                onClick={() => (openAccountsPanel ? openAccountsPanel() : router.push("/"))}
                className="inline-flex items-center rounded-[9px] border border-[color:var(--ctl-line)] bg-ctl-bg px-[10px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover"
              >
                {t("savingsGoals.emptyAction")}
              </button>
            }
          >
            {summary?.accounts_balance_total != null && summary.accounts_balance_total > 0
              ? t("savingsGoals.emptyLineWithBalance", {
                  amount: formatEur(summary.accounts_balance_total, "row"),
                })
              : t("savingsGoals.emptyLine")}
          </CardEmpty>
        )
      ) : (
        // A REFRESH keeps the figures that are already there at 60% instead of replacing them
        // with a skeleton. The wrapper carries the card's own 17px gap, so the answer, the rest
        // line and the list sit exactly where they did as siblings of the head.
        <div className={cn("flex flex-col gap-[17px]", dimmed && "opacity-60 transition-opacity")}>
          {/* The card's answer: what you have SAVED across every goal, read against what the
            goals add up to and how many are on track. The card used to open straight into the
            list, so the one figure that answers "how am I doing" had to be added up by eye. */}
          <CardAnswer
            value={formatEur(saved, "sum")}
            note={[
              // R18 — anchor: /dashboard/savings-goals takes no period; `current_balance` is
              // `Account.balance` converted to EUR, so this is what is standing there today.
              t("savingsGoals.answerAnchor"),
              t("savingsGoals.answerOf", { target: formatEur(targeted, "sum") }),
              t("savingsGoals.answerStatus", { onTrack: onTrackCount, reached: reachedCount }),
            ]}
          />

          {/* HER RATIO BAR, and it is the card's ONE shape in the full state: everything the
            goals ask for, and how far past it you already are. The overshoot is the only place
            the surplus above target gets a figure of its own — the answer states what you saved
            and the rows state each goal, but neither says "€ 712 more than you needed". */}
          {targeted > 0 && saved != null && (
            /* The BAR is detail too, not only its caption. The ijkpunt marks this whole block —
               meter and label together — and we had the marker on the caption alone, so rest
               removed the sentence explaining the bar and left the bar. A meter with nothing
               saying what it measures is the one thing worse than either half. */
            <CardDetail className="flex flex-col gap-[6px]">
              <span className="flex h-[8px] overflow-hidden rounded-[4px] bg-bg-elevated">
                <i
                  style={{
                    width: `${Math.min(100, (Math.min(saved, targeted) / targeted) * 100)}%`,
                    background: "rgb(var(--goal-mid))",
                  }}
                />
                {saved > targeted && (
                  <i
                    style={{
                      width: `${Math.min(100, ((saved - targeted) / targeted) * 100)}%`,
                      background: "rgb(var(--goal-end))",
                    }}
                  />
                )}
              </span>
              <div className="flex items-baseline justify-between gap-3 text-[10.5px] text-text-muted">
                <span>
                  {t("savingsGoals.barTargeted")}{" "}
                  <b className="tabular font-semibold text-text-secondary">
                    {formatEur(targeted, "sum")}
                  </b>
                </span>
                {saved > targeted && (
                  <span>
                    <b className="tabular font-semibold text-income">
                      {formatEur(saved - targeted, "sum")}
                    </b>{" "}
                    {t("savingsGoals.barOver")}
                  </span>
                )}
              </div>
            </CardDetail>
          )}

          {/* R17: her exception — the card's ONE shape, and it exists ONLY in rest. In the full
            state every ring already sits at the head of its own row beside the name and the two
            amounts, so a line of rings above the list would print the same arcs twice; rest
            removes the rows, and that is what frees the line. Three, because three 48px rings
            are what fits on one line of a masonry card, and the answer already counts the rest. */}
          {rest && (
            /* R17's shape class "22px · ringen" — the only resting shape on the board that is
               not a stripe, and the card's own language kept. Already drawn correctly at 22px
               with the percentages suppressed; this only names it. */
            <div className="flex items-center gap-3" data-vorm="ringen onder">
              {goals.slice(0, 3).map((goal) => (
                <GoalRing
                  key={goal.account_id}
                  pct={
                    goal.progress == null ? null : Math.min(100, Math.round(goal.progress * 100))
                  }
                  label={goal.name}
                  /* 22px and NO figure — her resting measure. This took the row defaults, so Zen
                     showed three 48px rings each printing its own percentage: the detail that
                     rest exists to remove, three times over, on the card that is supposed to be
                     a glance. */
                  size={22}
                  showPct={false}
                />
              ))}
            </div>
          )}

          {/* R17: DETAIL. Her test — "€ 14.200 saved of € 25.000, four on track, one reached" is
            what you would read out; per-goal names, badges, the remaining/required/projected
            sub-line and the divider rules are not. The block itself carries the marker and takes
            the plain <div> it replaces, never a wrapper around it. */}
          {/* 15px BETWEEN THE ROWS, and its absence is what the owner saw. Each row draws its
            rule on its own bottom edge with 13px of padding above it — which was right — and
            then the next row began at the rule with nothing under it: 13 above the line, 0
            below. Measured on her card, her rows sit 15px apart (1699 to 1714, and again 1777 to
            1792), so her rule has air on both sides. The rows themselves were already exact at
            63px, which is why measuring the row alone said this card was finished. */}
          <CardDetail className="flex flex-col gap-[15px]">
            {goals.map((goal) => (
              <SavingsGoalEditor
                key={goal.account_id}
                accountId={goal.account_id}
                name={goal.name}
                goal={goal.goal}
                targetDate={goal.target_date}
                alignOffset={EDITOR_ALIGN_OFFSET}
              >
                <GoalRow goal={goal} />
              </SavingsGoalEditor>
            ))}
          </CardDetail>

          <CardDashLegend answer={saved == null} detail={rowsPrintDash} />
        </div>
      )}
    </section>
  );
}
