"use client";

import Link from "next/link";

import { ExplainableAmount } from "@/components/dashboard/figure-explain";
import { daysInMonth, type MonthStanding } from "@/lib/budget-month";
import type { FigureTrace } from "@/lib/types";
import { formatEur } from "@/lib/utils";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { useT } from "@/lib/i18n/context";

/**
 * The four gauges — the designer's §4, the right-hand card of the screen's top row.
 *
 * One card, 2×2, cells separated by soft lines rather than gaps: label · figure · one line under
 * it. Her measurements, and every one of them is already a rung of R23's ladder, so nothing here
 * asked for an exception: the label is `.label-micro` (10.5px, .09em, 600, muted ink), the figure
 * is the serif at 23 in 500, the subline is 11.5.
 *
 * THE SUBLINE IS ONE LINE AND IS NEVER TRUNCATED — her words, and the reason every one of them is
 * short. A subline that needs an ellipsis is a subline that was written too long, not a layout to
 * be fixed with `overflow`.
 *
 * WHAT EACH SUBLINE IS FOR, because they are not decoration: the figure above it is a number and
 * the line under it is the one fact that makes the number readable. "€ 2.137" is unreadable until
 * you know it is 54% of the month's budget on day 7 of 30. So each of the four says the thing its
 * own figure cannot.
 *
 * WITHHELD IS NOT ZERO. `total_spent`, `total_available` and `total_to_target` are null when a
 * currency in the month has no exchange rate. `formatEur(null)` is the em-dash, and a gauge in that
 * state drops its subline rather than computing a percentage of a number it does not have — a "0%"
 * under a dash would be an answer where the screen has none.
 */
export function BudgetsGauges({
  budgeted,
  spent,
  spentTrace,
  available,
  availableTrace,
  toTarget,
  targetsWithoutKind,
  cost,
  expectedIncome,
  openingTotal,
  planTotal,
  envelopeCount,
  monthKey,
  standing,
}: {
  budgeted: number;
  spent: number | null;
  /** The board's `total_spent_trace` (`budget_spent.v1`): one line per envelope (#2058). */
  spentTrace?: FigureTrace | null;
  available: number | null;
  /**
   * The trace behind Available, so the figure can open its own explanation.
   *
   * IT CAME WITH THE FIGURE, like the pool's. The old board printed this total and held the only
   * way into `budget_board.v1` on the screen; taking the duplicate out would have taken the
   * explanation with it, and an explanation belongs on the figure it explains.
   */
  availableTrace?: FigureTrace | null;
  toTarget: number | null;
  /**
   * How many envelopes carry a target AMOUNT with no KIND — and therefore need nothing, because
   * the amount cannot be read without it.
   *
   * IT IS THE DIFFERENCE BETWEEN "MET" AND "NOT ASKED". Every target set before the six kinds
   * existed is in this state (the designer's ruling: the column shows an em-dash and `needed` is
   * 0), so on those installs the figure above is 0 for a reason that has nothing to do with being
   * on course. Saying "all met" there would be the most confident wrong thing this card could
   * say. The kind is chosen in the envelope detail, her step 4.
   */
  targetsWithoutKind: number;
  /**
   * What this month costs: every target's full monthly ask, before a euro of it is assigned.
   *
   * NOT A FIFTH GAUGE, and hers is the reason rather than the 2×2 grid: the four above answer *how
   * am I doing* and this answers *what kind of month is this*. *"Zet je hem als vijfde cel neer,
   * dan leest hij als een stand die je in de gaten houdt — en dat is hij niet: je kijkt er één keer
   * naar en dan begin je."* A different question in the same row would also make the four less
   * sharp, so it is a sentence under them.
   */
  cost: number;
  /**
   * What is likely to come in, averaged over the three months before this one — null when those
   * three months hold no transaction at all, or when the ledger has not seen all three from their
   * first day (#1622).
   *
   * THE MARGIN IS NOT COMPUTED WHILE IT IS GOOD NEWS, hers: *"het verschil reken je zelf — dat is
   * de marge, en zodra ik hem uitreken wordt hij een derde getal dat om een cel gaat vragen."*
   * When the income falls SHORT the sentence turns round and names the gap, because then it is
   * news rather than a subtraction.
   */
  expectedIncome: number | null;
  /** Σ of this month's opening balances — what the previous close carried into the envelopes. */
  openingTotal: number;
  /**
   * Σ `monthly_budget` over the plan's categories — the figure the Budgets dialog sets, the one a
   * new month starts from (`lib/budget-plan.ts`). `null` while the categories are still loading;
   * the reference line under Budgeted then says nothing rather than "€ 0".
   */
  planTotal: number | null;
  envelopeCount: number;
  monthKey: string;
  standing: MonthStanding;
}) {
  const t = useT();

  /* HALF A CENT IS THE FLOOR, NOT ZERO. Amounts are floats (ADR-0003), so a month that has spent
     nothing can still carry a rounding crumb, and her rule is explicit that a met target shows no
     second line: "nog € 0 nodig" may never reach the screen. */
  const nothingSpent = spent !== null && Math.abs(spent) < 0.005;
  const targetsMet = toTarget !== null && Math.abs(toTarget) < 0.005;
  const carriedIn = Math.abs(openingTotal) >= 0.005;
  /* NO ENVELOPE, NO VERDICT (#1538). With nothing on the board, "all met" and "not started yet"
     are sentences about envelopes that do not exist — a fresh instance read "not started yet"
     beside a dashboard that had spent € 157 that month. The figures stay, and so does the count
     under Budgeted; these two lines go. */
  const noEnvelopes = envelopeCount === 0;

  const previousMonth = new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(
    new Date(Number(monthKey.slice(0, 4)), Number(monthKey.slice(5, 7)) - 2, 1),
  );

  const costLine = monthCostLine();

  return (
    /* HER §4 OF 11 SEPTEMBER 2026: "de restruimte van de peilingenkaart gaat naar de cellen:
       gelijke rijen, subregel op de bodem." The two cards of the top row are grid items and
       therefore already the same height, so whatever the left-hand card is taller by used to pool
       UNDER the four cells as a band of nothing. It goes into the cells now — `flex-1` on the grid
       hands them the height, `grid-rows-2` splits it evenly, and each cell pushes its subline to
       its own floor. The four sublines then sit on one line across the card instead of each
       floating under its own figure. */
    <div className="flex h-full flex-col overflow-hidden rounded-[14px] border border-border bg-[color:rgb(var(--c-card-bg))]">
      <div className="grid flex-1 grid-cols-2 grid-rows-2">
        <Gauge
          label={t("settingsEnvelopes.budgeted")}
          value={formatEur(budgeted, "row")}
          /* HER RULING OF 19 SEPTEMBER 2026 (#909): a reference in place of a sentence. Beside
             the figure a month begins with, one plain text link naming where it comes from — the
             monthly plan the Budgets dialog sets — and jumping to that dialog. Not a sub-text
             (those left with #997): this line stands by a number and names the number's origin.
             11.5 in the subtle ink, amount in the row notation, no button. */
          sub={
            <>
              {t("budgets.kicker.envelopes", { count: envelopeCount })}
              {planTotal !== null && (
                <>
                  {" · "}
                  <Link
                    href="/?plan=budgets"
                    className="text-text-subtle underline decoration-border-strong underline-offset-[3px] transition-colors hover:text-text-primary"
                  >
                    {t("budgets.gauge.fromPlan", { amount: formatEur(planTotal, "row") })}
                  </Link>
                </>
              )}
            </>
          }
          edge="right bottom"
        />
        <Gauge
          label={t("settingsEnvelopes.spent")}
          value={
            <ExplainableAmount
              trace={spentTrace}
              figure="budget_spent.v1"
              formatted={formatEur(spent, "row")}
              label={t("figures.explain", { name: t("settingsEnvelopes.spent") })}
              panelId="budgets-total-spent"
              className="num tabular"
            />
          }
          sub={spentSubline()}
          edge="bottom"
        />
        <Gauge
          label={t("settingsEnvelopes.available")}
          value={
            <ExplainableAmount
              trace={availableTrace}
              figure="budget_board.v1"
              formatted={formatEur(available, "row")}
              label={t("figures.explain", { name: t("settingsEnvelopes.available") })}
              panelId="budgets-total-available"
              className="num tabular"
            />
          }
          /* EMPTY WHERE THERE IS NOTHING TO SAY, which is hers: with no opening balance this line
           would be "€ 0 from August", and a zero that was never carried is not a fact. */
          sub={
            carriedIn
              ? t("budgets.gauge.carriedFrom", {
                  amount: formatEur(openingTotal, "row"),
                  month: previousMonth,
                })
              : ""
          }
          edge="right"
        />
        <Gauge
          label={t("budgets.gauge.toTarget")}
          value={formatEur(toTarget, "row")}
          sub={
            toTarget === null || noEnvelopes
              ? ""
              : targetsWithoutKind > 0
                ? t("budgets.gauge.noKindYet", { count: targetsWithoutKind })
                : targetsMet
                  ? t("budgets.gauge.allMet")
                  : t("budgets.gauge.acrossEnvelopes")
          }
        />
      </div>
      {/* HER DECISION 1, UNDER THE FOUR AND INSIDE THE SAME CARD. Set apart by a hairline rather
          than by a gap, like the lines between the cells: it belongs to this card and is not one
          of its cells. NOT ITALIC — her own text sets the sentence in italics, and the sans it is
          set in has no italic face loaded, so the browser would slant an upright one. The
          muted 11.5 is the register the four sublines already use for "the fact that makes the
          figure readable", which is what this sentence is for the whole card. */}
      {costLine && (
        <p className="border-t border-border-soft px-[20px] py-[13px] text-[11.5px] leading-[1.5] text-text-muted [text-wrap:pretty]">
          {costLine}
        </p>
      )}
    </div>
  );

  /**
   * Her sentence, in the three states it has.
   *
   * NOTHING AT ALL when no envelope carries a target: "this month costs € 0" is not a fact about a
   * household, it is a fact about a screen nobody has filled in yet. The cost alone when there are
   * fewer than three months to average — an estimate needs something to estimate from, and the
   * clause names its own window out loud precisely so it can be believed.
   */
  function monthCostLine(): string {
    if (!Number.isFinite(cost) || cost < 0.005) return "";
    if (expectedIncome === null || !Number.isFinite(expectedIncome))
      return t("budgets.monthCost.costOnly", { cost: formatEur(cost, "row") });
    /* THE FIGURES GO STRAIGHT INTO `t()`. They land inside a sentence, where tabular digits are
       actively wrong — padded to a common width mid-prose — and `check-amount-tabular.mjs` grants
       that exemption syntactically, to an amount that is an argument to a translation call. */
    if (expectedIncome < cost - 0.005)
      return t("budgets.monthCost.short", {
        cost: formatEur(cost, "row"),
        income: formatEur(expectedIncome, "row"),
        gap: formatEur(cost - expectedIncome, "row"),
      });
    return t("budgets.monthCost.line", {
      cost: formatEur(cost, "row"),
      income: formatEur(expectedIncome, "row"),
    });
  }

  function spentSubline(): string {
    /* A PAST MONTH DOES NOT CHANGE REGISTER — her section 4, V3 of 9 September: the day counter
       simply runs full (`31 van 31 dagen`). It used to read "month closed", which was a different
       kind of sentence in the same slot and stopped being true when the close went. */
    if (standing.state === "past")
      return t("budgets.kicker.dayOf", { day: daysInMonth(monthKey), days: daysInMonth(monthKey) });
    if (spent === null || noEnvelopes) return "";
    if (nothingSpent) return t("budgets.gauge.notStarted");
    /* THE PERCENTAGE IS OF WHAT WAS BUDGETED, not of what came in — this gauge sits under
       "Spent" and the question it answers is how much of the plan has gone. With nothing budgeted
       there is no denominator and no percentage; the day alone still says where in the month the
       reader is. */
    const day =
      standing.state === "current"
        ? t("budgets.kicker.dayOf", { day: standing.day, days: standing.days })
        : "";
    if (budgeted < 0.005) return day;
    const pct = `${Math.round((spent / budgeted) * 100)}%`;
    return day ? `${pct} · ${day}` : pct;
  }
}

/**
 * One cell.
 *
 * The dividing lines are BORDERS ON THE CELLS rather than gaps in the grid, which is what makes
 * them run edge to edge: a gap would leave the card's own background showing through in a cross,
 * and her drawing has two straight lines.
 */
function Gauge({
  label,
  value,
  sub,
  edge = "",
}: {
  label: string;
  /** A node rather than a string: Spent and Available open their own explanation. */
  value: React.ReactNode;
  /** A node too since #909: the Budgeted subline carries a text link to the plan. */
  sub: React.ReactNode;
  edge?: string;
}) {
  const edges = [
    edge.includes("right") ? "border-r border-border-soft" : "",
    edge.includes("bottom") ? "border-b border-border-soft" : "",
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={`flex flex-col px-[20px] py-[18px] ${edges}`}>
      <div className="label-micro">{label}</div>
      {/* `.num` RATHER THAN `font-serif` PLUS TRACKING, and `check-amount-tabular.mjs` is why: it
          brings tabular figures with it. Four amounts stacked in a 2x2 is exactly the column the
          body face's proportional digits misalign, and the utility already carries the serif, the
          ss01 feature and the -0.01em this cell was setting by hand. */}
      <div className="num mb-[9px] mt-[8px] text-[23px] leading-none text-text-primary">
        {value}
      </div>
      {/* ON THE CELL'S FLOOR — `mt-auto` rather than a fixed gap, which is her §4: the leftover
          height of the card is spent here, between the figure and the line under it, so the four
          sublines line up with each other. The slot keeps its height whether or not there is a
          sentence in it, so a cell with one empty subline does not sit 17px shorter than its
          neighbour. The MINIMUM gap is the figure's own `mb-[9px]` above — margins do not collapse
          in a flex column, so the two add up and `mt-auto` only ever adds to nine, never below it.
          (The first draft put `mt-[9px]` and `[margin-top:auto]` on this one element, which is two
          rules for one property and a coin toss over which the build emits last.) */}
      <div className="mt-auto min-h-[17px] text-[11.5px] leading-[1.45] text-text-muted">{sub}</div>
    </div>
  );
}
