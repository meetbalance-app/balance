"use client";

import { useState } from "react";

import { BudgetsGauges } from "@/components/budgets/budgets-gauges";
import { BudgetsHeader } from "@/components/budgets/budgets-header";
import { AFTER_PAGE_HEAD } from "@/components/ui/page-head";
import { cn } from "@/lib/utils";
import { BudgetsList } from "@/components/budgets/budgets-list";
import { BudgetsPoolCard } from "@/components/budgets/budgets-pool-card";
import { BudgetsAssignBar } from "@/components/budgets/budgets-assign-bar";
import { BudgetsOutsideLine } from "@/components/budgets/budgets-outside-line";
import { monthKeyOf, monthStanding } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import { useBudgetEnvelopes, useCategories, useCategoryName } from "@/hooks/use-api";
import { planTotal } from "@/lib/budget-plan";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";

/**
 * The Budgets screen the designer delivered on 7 September — step 1 of nine: the head, the month
 * picker and the three month states (her §2 and §9).
 *
 * HER BUILD ORDER PUTS THIS FIRST AND SAYS WHY: "De drie standen eerst, ook al is de rest nog leeg.
 * Alles hierna hangt aan de maandstand." Everything else on the screen — the four gauges, the list
 * and the assign bar — reads the month this component pages through.
 *
 * ONE PAGE, NOT TWO. This was briefly built beside the old board at `/budgets/preview`, on her
 * ruling that the existing table stays untouched until the last step. The owner overruled that on
 * 8 September and he is right: a second address is a half-state a reader can land on, and nobody
 * asked for two Budgets pages. So `/budgets` IS this screen, and the old board lived inside it —
 * under her head rather than beside it — until each of its parts had a replacement that worked.
 * Her concern was honoured by construction rather than by a separate route, and it is now spent:
 * the last of that board, its assign row, came out with the bar below.
 *
 * ONE MONTH, HELD HERE. The board owned a month of its own; with the head above it that made two
 * month states on one screen that knew nothing of each other, so paging the head left the board on
 * another month. Every block now reads the month this component holds, and the head's picker is the
 * only one on the screen.
 *
 * THE SCREEN NO LONGER ENDS IN A FOOT, and that is her §10 of 9 September: *"Niets. De voet
 * vervalt volledig; de sommenrij van de lijst is de onderkant."* What stood there was one button,
 * `Terug naar september`, and it was never a closing action — *"het was bladeren"* — so it moved
 * up beside the month picker where it belongs. The screen now ends where the data ends, which is
 * the better bottom of the two: a totals row is an answer, a strip with a loose button is not.
 *
 * NOTHING ON IT SPEAKS OF CLOSING ANY MORE. The kicker said "afgesloten op 1 september", the Spent
 * gauge said "month closed", the red row had a sentence of its own for a closed month and the pool
 * card had a chip for it. All four went with the close: since B2 the balance runs on its own, so
 * "a month that has gone by" and "a month that was closed" are one fact, and her §2 gives it one
 * word.
 */
export function BudgetsScreen() {
  const [monthKey, setMonthKey] = useState(() => monthKeyOf(installationToday()));
  const board = useBudgetEnvelopes(monthKey);
  // The plan's total for the reference line under Budgeted (#909) — the same cached query the
  // Budgets dialog reads, so the two figures cannot differ.
  const categories = useCategories();
  /* A BUILT-IN CATEGORY IS NAMED IN THE READER'S LANGUAGE, not in the column the board sends. The
     row below puts these names in a sentence, which is the one place a raw English "Clothing" in a
     Dutch line would be unmissable. */
  const catName = useCategoryName();

  const standing = monthStanding(monthKey, installationToday(), {
    // WITHHELD READS AS NOT-YET-SPENT, and that is the right way round here. `total_spent` is null
    // when a currency has no rate, and the only thing this feeds is "is this a brand-new month" —
    // so an unmeasurable total means the kicker says "day 1 of 30" rather than "new month". It
    // errs toward the ordinary sentence, never toward a claim about money.
    spent: board.data?.total_spent ?? 0,
  });

  return (
    <div className="space-y-6 sm:space-y-7">
      {/* THE HEAD AND THE TOP ROW ARE ONE CHILD of this page's rhythm — the owner's ruling of
        12 September 2026 that the cards at the top of Envelopes start where the dashboard's do.
        As two children of `space-y-6 sm:space-y-7` the gap between them was the gap between two
        CARDS, 28px, and with the struck sub-text above it the first card sat at 240 against the
        dashboard's 198. Inside one box they spend `AFTER_PAGE_HEAD` instead, and the 28 goes on
        doing its one job: separating this block from the board below it. */}
      <div>
        <BudgetsHeader
          monthKey={monthKey}
          onMonthChange={setMonthKey}
          standing={standing}
          envelopeCount={board.data?.items.length ?? 0}
          firstMonth={board.data?.first_month ?? null}
        />
        {/* HER TOP ROW: the answer on the left at 1.35 to the gauges' 1, which is the ratio her
            drawing measures. They are one row and not two cards that happen to be adjacent — the
            gauges are what makes the answer readable, so they may not wrap apart on a desktop. */}
        <div className={cn(AFTER_PAGE_HEAD, "grid gap-[14px] lg:grid-cols-[1.35fr_1fr]")}>
          <BudgetsPoolCard
            pool={board.data?.ready_to_assign ?? null}
            envelopes={board.data?.total_available ?? null}
            accounts={board.data?.accounts_total ?? null}
            red={(board.data?.items ?? []).flatMap((item) =>
              item.available_amount !== null && item.available_amount < -0.005
                ? [
                    {
                      categoryId: item.category_id,
                      name: catName(item.category_id, item.category_name),
                      shortfall: -item.available_amount,
                    },
                  ]
                : [],
            )}
            overspent={board.data?.total_overspent ?? null}
            trace={board.data?.ready_to_assign_trace}
            monthKey={monthKey}
            standing={standing}
          />
          {/* HER §4, THE RIGHT-HAND CARD OF THE TOP ROW. It renders before the board answers: every
          figure is null then and reads as an em-dash, which is the honest empty state — a screen
          that showed zeros while the numbers were still coming would be wrong for a second and
          nobody would know which second. The left-hand card (§3) lands beside it next. */}
          <BudgetsGauges
            budgeted={board.data?.total_budgeted ?? 0}
            spent={board.data?.total_spent ?? null}
            spentTrace={board.data?.total_spent_trace}
            available={board.data?.total_available ?? null}
            availableTrace={board.data?.total_available_trace}
            toTarget={board.data?.total_to_target ?? null}
            targetsWithoutKind={
              (board.data?.items ?? []).filter(
                (item) => item.target_amount !== null && item.target_type === null,
              ).length
            }
            cost={board.data?.month_cost ?? 0}
            expectedIncome={board.data?.expected_income ?? null}
            openingTotal={
              sumAmounts(
                (board.data?.items ?? []).map((item) => item.opening_balance),
                getBaseCurrency(),
              ) ?? Number.NaN
            }
            planTotal={categories.data ? planTotal(categories.data) : null}
            envelopeCount={board.data?.items.length ?? 0}
            monthKey={monthKey}
            standing={standing}
          />
        </div>
      </div>
      {/* HER §5 ASSIGN BAR, and the last piece of the old board leaves with it. What stood here was
          a Settings card — icon tile, title, description, Help mark — wrapped round a five-column
          form with `Allocate (+) / Adjust (+/-) / Move (→)` in it. Her bar is one line of fields
          with no chrome at all, and its three verbs each carry their own direction, so the reader
          never types a minus. The Help mark moved up into the head, where her §2 puts it. */}
      <BudgetsAssignBar monthKey={monthKey} />
      {/* `#envelopes` is the hook `e2e/budgets-overflow.spec.ts` measures through. It came with the
          section from Settings, where it was the anchor the settings nav scrolled to; here it is
          only that hook, and it now wraps the list whose row widths the spec is about. */}
      <div id="envelopes">
        <BudgetsList monthKey={monthKey} />
        {/* HER F29 (#1079, answer of 20 September 2026): one line UNDER the board counting what
            this month spent in categories without an envelope, with a route to them. It leaves
            her §10 standing — no foot, no button — because it is a count of what falls outside
            the board, which she placed below the sums row rather than on the board. */}
        <BudgetsOutsideLine monthKey={monthKey} />
      </div>
    </div>
  );
}
