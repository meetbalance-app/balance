"use client";

import { ShoppingBag } from "lucide-react";

import { ExplainableAmount } from "@/components/dashboard/figure-explain";

import { BudgetsRedRow, type RedEnvelope } from "@/components/budgets/budgets-red-row";
import { type MonthStanding } from "@/lib/budget-month";
import type { FigureTrace } from "@/lib/types";
import { cn, formatEur } from "@/lib/utils";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { useT } from "@/lib/i18n/context";
import { stroke16 } from "@/lib/icon-stroke";

/**
 * *Nog te verdelen* — the designer's §3, the left-hand card and the screen's one answer.
 *
 * HER HEAD CARRIES STATE, NEVER VALUE (her R1): the tile and the title say what this card is, the
 * chip says how the month is doing, and the figure below is the only number in it. A head that
 * printed the amount would be saying it twice, once where it cannot be read in context.
 *
 * THE STATE LADDER IS HERS AND ITS ORDER IS THE WHOLE OF IT. Read straight off her drawing rather
 * than paraphrased from the spec, because the order is what decides which of two true things a
 * reader is told:
 *
 *     pool below zero       -> a month ahead: "waiting for salary"; this month: "over-allocated"
 *     an envelope in the red -> "{n} envelope(s) in the red"
 *     otherwise             -> "in balance"
 *
 * So an over-allocated month with a red envelope reports being over-allocated: the pool is the
 * card's subject, and the red envelope has its own line underneath. And a month AHEAD that is
 * below zero is not a warning at all — the salary has not arrived yet, which is the ordinary shape
 * of assigning ahead, and her chip says so in its own words.
 *
 * THE CHIP "AFGESLOTEN" IS GONE, and that is her ruling of 9 September 2026 in her own words: *"De
 * chip afgesloten gaat eruit: een voorbije maand krijgt gewoon de chip die bij zijn stand hoort."*
 * A past month is not a state of the pool, it is a fact about the month, and the SENTENCE is where
 * it belongs — because what a reader needs to be told about a past month is that they may still
 * change it.
 *
 * THE SENTENCE IS VOORRAAD-TAAL NOW, and where a month is unusual the unusual thing wins: *"Normaal
 * zegt de zin waar het geld staat; staat er iets bijzonders, dan noemt de zin dát en niet de gewone
 * stand."* Five sentences, hers, one per case — past, over-allocated, assigned ahead, holding
 * ahead, and the ordinary one.
 *
 * ONLY A NEGATIVE FIGURE TAKES COLOUR (her R11), and the minus sign lives in the glyph rather than
 * being prefixed — `formatEur` already does that. A positive pool is ink like every other figure
 * on the screen; colouring it green would make "in balance" look like an achievement rather than
 * the resting state it is.
 *
 * UNDER A HAIRLINE, THE ENVELOPES. `BudgetsRedRow` is the lower half of her §3, and it reports
 * what this card's chip cannot: the chip is about the POOL and that line is about the ENVELOPES.
 * Her ladder lets one say over-allocated while the other names the envelope that is short, which
 * is two true things about one month, each where a reader can act on it.
 *
 * THE METER IS WHAT IS IN ENVELOPES OVER WHAT IS ON THE ACCOUNTS, and both ends changed with B2.
 * Her drawing's ends read "In enveloppen EUR 3.945" against "Binnengekomen"; the right-hand end is
 * the accounts now, because the pool is a stock and `accounts = envelopes + pool` is the identity
 * the whole screen rests on (her R18). A meter whose ends did not add up to the figure between
 * them would be drawing a different sum from the one it sits under.
 *
 * THE LEFT-HAND END IS `total_available`, NOT `total_budgeted`, and the two came apart with B2. Her
 * drawing had them equal because nothing carried then; under a running balance "in enveloppen" is
 * what the envelopes HOLD — what carried in plus what was assigned, less what was spent — and only
 * that figure closes the identity. `max(accounts, envelopes)` stays the denominator so the bar
 * cannot overflow when more is held than is on the accounts; that over-allocation is what the chip
 * and the sentence are for.
 */
export function BudgetsPoolCard({
  pool,
  envelopes,
  accounts,
  red,
  overspent,
  trace,
  monthKey,
  standing,
}: {
  /** `ready_to_assign`. Null when a currency has no rate, or the envelopes total is withheld. */
  pool: number | null;
  /** `total_available` — what the envelopes HOLD, which is the half of the identity the pool is
   *  the other half of. Null on the same condition as `pool`. */
  envelopes: number | null;
  /** `accounts_total` on the peildatum. Null on the same condition as `pool` — the two are halves
   *  of one subtraction, and printing the half that happened to convert is worse than neither. */
  accounts: number | null;
  /** Every envelope standing below zero: the count drives the chip, the names drive the row. */
  red: RedEnvelope[];
  /**
   * What the envelopes are SHORT this month, as a positive figure — `total_overspent`.
   *
   * IT IS THE THIRD TERM OF HER IDENTITY AND THAT IS WHY IT IS ON THE SCREEN. Since 10 September
   * the pool reads past a red envelope, so `pool + in envelopes + overspent = on the accounts`.
   * Her condition for accepting that extra term was that a reader can see it: *"Een som met een
   * term erbij is pas een regel als die term op het scherm staat; anders is het een gat."* It is
   * summed on the server off the same rows the other two come from, never here. Null on the same
   * condition as `envelopes` (#2011), and then no line is drawn: the sentence says it is withheld.
   */
  overspent: number | null;
  /**
   * The pool's reconciling trace, so the figure can open its own explanation.
   *
   * IT CAME WITH THE FIGURE. The old board printed this amount too, and carried the only way into
   * `ready_to_assign.v1` on the screen; removing that duplicate would have taken the explanation
   * with it. An explanation belongs on the figure it explains, and after this commit the figure is
   * here.
   */
  trace?: FigureTrace | null;
  monthKey: string;
  standing: MonthStanding;
}) {
  const t = useT();

  const over = pool !== null && pool < -0.005;
  const state: PoolState = over
    ? standing.state === "future"
      ? "awaitingSalary"
      : "overAllocated"
    : red.length > 0
      ? "red"
      : "balanced";

  const monthName = (offset: number) =>
    new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(
      new Date(Number(monthKey.slice(0, 4)), Number(monthKey.slice(5, 7)) - 1 + offset, 1),
    );

  /* The bar cannot exceed its track: `max(accounts, envelopes)` is the denominator, so a month
     holding more than is on the accounts reads as full rather than as an overflow nobody drew.
     With neither figure the bar is empty — a fill computed from nothing would be a claim. */
  const held = envelopes ?? 0;
  const denominator = Math.max(accounts ?? 0, held);
  const fill = denominator > 0.005 ? Math.min(100, (held / denominator) * 100) : 0;

  return (
    <div className="rounded-[14px] border border-border bg-[color:rgb(var(--c-card-bg))] px-[22px] py-[20px]">
      <div className="flex items-center justify-between gap-[12px]">
        <div className="flex items-center gap-[10px]">
          <span className="grid h-[28px] w-[28px] place-items-center rounded-[8px] bg-bg-elevated text-text-secondary">
            <ShoppingBag size={14} strokeWidth={stroke16(1.3)} aria-hidden />
          </span>
          <span className="font-serif text-[17px] text-text-primary">
            {t("settingsEnvelopes.readyToAssign")}
          </span>
        </div>
        {/* Her ladder starts at the pool, so a withheld one stands on no rung: no chip (#1954). */}
        {pool !== null && (
          <span
            className={cn(
              "whitespace-nowrap rounded-pill px-[8px] py-[3px] text-[10.5px] font-semibold tracking-[.02em]",
              state === "balanced"
                ? "bg-income-soft text-income-text"
                : "bg-expense-soft text-expense-text",
            )}
          >
            {chipLabel()}
          </span>
        )}
      </div>

      <div
        className={cn(
          "num mt-[22px] text-[40px] leading-none",
          over ? "text-expense-text" : "text-text-primary",
        )}
      >
        <ExplainableAmount
          trace={trace}
          figure="ready_to_assign.v3"
          formatted={formatEur(pool, "row")}
          label={t("figures.explain", { name: t("settingsEnvelopes.readyToAssign") })}
          panelId="budgets-ready-to-assign"
          /* The digit guarantee sits on the element that HOLDS the digits: `check-amount-tabular`
             follows the amount to its own render site, and an inherited promise is not one it can
             see. */
          className="num tabular"
        />
      </div>

      <p className="mt-[12px] max-w-[460px] text-[11.5px] leading-[1.6] text-text-secondary [text-wrap:pretty]">
        {sentence()}
      </p>
      {/* HER SECOND LINE, and it appears exactly where there is something to say. Same ink and
          same size as the sentence above it — hers — and gone the moment every envelope is at zero
          or above. It is not a warning: the chip and the row below already report the red. This
          line exists so the three figures a reader can add up are all in view at once. */}
      {overspent !== null && overspent >= 0.005 && (
        <p className="mt-[4px] max-w-[460px] text-[11.5px] leading-[1.6] text-text-secondary [text-wrap:pretty]">
          {t("budgets.pool.said.red", { amount: formatEur(overspent, "row") })}
        </p>
      )}

      <div className="mt-[20px] flex h-[6px] overflow-hidden rounded-[3px] bg-bg-elevated">
        <span
          className="rounded-[3px] bg-text-primary"
          style={{ width: `${fill.toFixed(1)}%` }}
          aria-hidden
        />
      </div>
      {/* NEVER MORE TEXT THAN THIS — hers. Two ends, each one phrase, each on one line. */}
      <div className="mt-[8px] flex justify-between text-[10.5px] tracking-[.02em] text-text-muted">
        <span className="whitespace-nowrap">
          {t("budgets.pool.inEnvelopes", { amount: formatEur(envelopes, "row") })}
        </span>
        <span className="whitespace-nowrap">
          {t("budgets.pool.onAccounts", { amount: formatEur(accounts, "row") })}
        </span>
      </div>

      <BudgetsRedRow red={red} monthKey={monthKey} />
    </div>
  );

  function chipLabel(): string {
    if (state === "awaitingSalary") return t("budgets.pool.chip.awaitingSalary");
    if (state === "overAllocated") return t("budgets.pool.chip.overAllocated");
    if (state === "red") return t("budgets.pool.chip.red", { count: red.length });
    return t("budgets.pool.chip.balanced");
  }

  /**
   * One sentence per state, hers.
   *
   * A WITHHELD POOL GETS ITS OWN, and it is the one her drawing has no panel for: with no rate for
   * a currency in the month there is no figure and therefore nothing true to say about assigning
   * it. Saying so beats printing the sentence for a state the screen cannot know it is in.
   */
  function sentence(): string {
    // A BIJZONDERHEID WINS OVER THE ORDINARY STAND — hers. A past month is the first of them: what
    // a reader needs to hear is not where the money is but that they may still change it.
    if (standing.state === "past") return t("budgets.pool.said.past", { month: monthName(0) });
    if (pool === null) return t("budgets.pool.said.withheld");
    if (state === "awaitingSalary")
      return t("budgets.pool.said.awaitingSalary", {
        amount: formatEur(-pool, "row"),
        month: monthName(0),
      });
    if (state === "overAllocated")
      return t("budgets.pool.said.overAllocated", { amount: formatEur(-pool, "row") });
    if (standing.state === "future")
      return t("budgets.pool.said.aheadReady", {
        month: monthName(-1),
        next: monthName(0),
      });
    return t("budgets.pool.said.balanced", { amount: formatEur(envelopes, "row") });
  }
}

type PoolState = "awaitingSalary" | "overAllocated" | "red" | "balanced";
