"use client";

import { useState } from "react";
import { ChevronDown } from "lucide-react";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn, formatEur } from "@/lib/utils";
import { useAutoAssign, useAutoAssignPreview, useCategoryName } from "@/hooks/use-api";
import { useWorksThrough } from "@/components/budgets/budgets-works-through";
import { useT } from "@/lib/i18n/context";
import { useUndoToast } from "@/components/ui/undo-toast";
import { ApiError } from "@/lib/api";

type Strategy =
  | "toTarget"
  | "likeLastMonth"
  | "averageAssigned"
  | "averageSpent"
  | "spentLastMonth"
  | "reduceOverfunding"
  | "allBack"
  | "resetAvailable";

/**
 * Her order, widened to eight on 10 September 2026 — and the shape of the menu is the reason the
 * three that arrived sit where they do.
 *
 * FIVE ASK THE POOL FOR MONEY and three hand it back, so the line between them is the whole of the
 * grouping: above it, ways of deciding how much an envelope should get; below it, ways of undoing
 * that. `reduceOverfunding` is the first of the giving-back three because it is the narrowest —
 * only what sits above a target — and `resetAvailable` is last because it is the widest: every
 * envelope to zero, carried balance included.
 */
const ORDER: Strategy[] = [
  "toTarget",
  "likeLastMonth",
  "averageAssigned",
  "averageSpent",
  "spentLastMonth",
  "reduceOverfunding",
  "allBack",
  "resetAvailable",
];

/**
 * *Automatisch toewijzen* - her menu, and the same eight actions her selection band runs.
 *
 * EVERY LINE CARRIES ITS OWN FIGURE, which is the whole reason this is a menu and not eight
 * buttons: "Tot hun streefbedrag EUR 132" is a sentence a reader can decide on, and "Tot hun
 * streefbedrag" on its own is a leap. One request answers all eight, because each figure is capped
 * by the same pool and eight separate answers could disagree about how much of it is left.
 *
 * THE FIGURE IS WHAT WOULD ACTUALLY MOVE. Each strategy names what an envelope should BECOME rather
 * than an amount to add, so a line's number is the net effect of pressing it -- an envelope already
 * at last month's figure moves by nothing. And it is capped: when the pool cannot cover the wish,
 * the line says so in its own words rather than promising a figure the month cannot pay.
 *
 * R14: it happens, and the pill says what happened with the number in it. No confirmation, because
 * the same menu holds the way back -- "everything back to Ready to assign" is one line down.
 */
export function BudgetsAutoAssign({
  monthKey,
  selection,
  onDone,
}: {
  monthKey: string;
  /** Her §8: the same actions over what the reader ticked. Empty means the whole month. */
  selection?: string[];
  onDone?: () => void;
}) {
  const t = useT();
  const showUndo = useUndoToast();
  /* A BUILT-IN CATEGORY IS NAMED IN THE READER'S LANGUAGE, not in the column the server sends. */
  const catName = useCategoryName();
  /* A CHANGE TO A MONTH THAT HAS BEEN SAYS HOW FAR IT REACHES — her §9, point 4, in the pill. */
  const worksThrough = useWorksThrough(monthKey);
  const run = useAutoAssign();
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const preview = useAutoAssignPreview(monthKey, open && !selection?.length);
  const figures = new Map((preview.data?.options ?? []).map((o) => [o.strategy as Strategy, o]));

  return (
    <div className="flex items-center gap-[10px]">
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button type="button" className="btn-ghost" disabled={run.isPending}>
            {t("budgets.auto.menu")}
            <ChevronDown size={13} strokeWidth={1.6} aria-hidden />
          </button>
        </PopoverTrigger>
        <PopoverContent className="w-[300px] p-[6px]" align="end">
          {ORDER.map((strategy) => {
            const figure = figures.get(strategy);
            return (
              <div key={strategy}>
                {/* HER LINE, above the one that hands everything back: the four above it ask the
                    pool for money and this one returns it, which is a different kind of act. */}
                {strategy === "reduceOverfunding" && (
                  <div className="my-[4px] h-px bg-border-soft" />
                )}
                <button
                  type="button"
                  disabled={run.isPending}
                  onClick={() => void apply(strategy)}
                  className="flex w-full items-center justify-between gap-[12px] rounded-[8px] px-[10px] py-[8px] text-left text-[13px] text-text-primary transition-colors hover:bg-bg-elevated"
                >
                  <span>{t(`budgets.auto.${strategy}`)}</span>
                  {figure && (
                    <span
                      className={cn(
                        "num flex-none text-[11.5px]",
                        figure.applies < 0 ? "text-income-text" : "text-text-muted",
                      )}
                    >
                      {/* Money back to the pool: the sign says so, not the ink alone (ADR-0017). */}
                      {figure.applies < 0 && "+"}
                      {formatEur(Math.abs(figure.applies), "row")}
                    </span>
                  )}
                </button>
                {/* NOT ENOUGH TO GO ROUND is the one thing the figure alone cannot say: a capped
                    line and a line that only ever wanted that much look identical. */}
                {figure && figure.wanted > figure.applies + 0.005 && (
                  <div className="px-[10px] pb-[6px] text-[10.5px] text-warn">
                    {t("budgets.auto.short", {
                      count: formatEur(figure.applies, "row"),
                      wanted: formatEur(figure.wanted, "row"),
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </PopoverContent>
      </Popover>
      {failed && (
        <span role="alert" className="text-[11.5px] text-expense-text">
          {t(failed)}
        </span>
      )}
    </div>
  );

  /**
   * What the pill says, in up to three clauses — hers, and each one earns its place.
   *
   * THE COUNT IS HER V8 OF 9 SEPTEMBER, and it is what makes filling in board order defensible
   * rather than merely simple: *"de pil noemt wat er gebeurd is, met een telling. De lezer die ziet
   * dat drie rijen niets kregen, weet dat het niet aan de rijen lag maar aan de pot."* It appears
   * only where the pot bit — where everything fitted, a count of five out of five is noise.
   *
   * THE DATED CLAUSE IS HER V6 OF 10 SEPTEMBER. Filling strictly by when money is needed would
   * reorder the board; she keeps the reader's own order, because *"een machine die de
   * volgorde omgooit die je net hebt gemaakt, neemt een besluit dat jij al genomen had"*. The gap
   * that order would have closed is real, so the sentence closes it: *"Huur vervalt deze maand en
   * is nog leeg."* The server names the envelope, since only it knows what falls due when.
   */
  function said(result: {
    applies: number;
    eligible_count: number;
    funded_count: number;
    unfunded_dated_category_id: string | null;
    unfunded_dated_category_name: string | null;
  }): string {
    if (result.applies < 0) {
      return t("budgets.auto.pillBack", { amount: formatEur(-result.applies, "row") });
    }
    /* THE FORMATTER IS CALLED INSIDE `t(...)` RATHER THAN HOISTED, and `check-amount-tabular.mjs`
       is why: an amount handed to a translation function lands in a sentence and is exempt from the
       digit-width rule, but the gate reads that syntactically. Through a local const it sees an
       unprotected figure and says so — correctly, since it cannot know where the const goes. */
    const short = result.funded_count < result.eligible_count;
    const head = short
      ? t("budgets.auto.pillShort", {
          amount: formatEur(result.applies, "row"),
          count: result.funded_count,
          total: result.eligible_count,
        })
      : t("budgets.auto.pill", { amount: formatEur(result.applies, "row") });
    if (!result.unfunded_dated_category_id) return head;
    /* THE NAME GOES THROUGH `useCategoryName`, like every other category name on this screen: a
       built-in category is named in the reader's own language, and this sentence is the last place
       a raw English "Rent" inside a Dutch pill would be unmissable. */
    const name = catName(
      result.unfunded_dated_category_id,
      result.unfunded_dated_category_name ?? "",
    );
    return `${head} · ${t("budgets.auto.pillDueAndEmpty", { name })}`;
  }

  async function apply(strategy: Strategy) {
    if (run.isPending) return;
    setFailed(null);
    setOpen(false);
    try {
      const result = await run.mutateAsync({
        month_key: monthKey,
        strategy,
        category_ids: selection?.length ? selection : null,
      });
      showUndo({ message: worksThrough(said(result), result.applies) });
      onDone?.();
    } catch (err) {
      /* A CLOSED MONTH IS THE ONE REFUSAL A RUN CAN NAME (#2240). The row's own reason speaks of
         "that envelope", and a run reaches many, so it has a sentence of its own. */
      const closed = err instanceof ApiError && err.code === "budgets.month_closed";
      setFailed(closed ? "budgets.auto.monthClosed" : "budgets.auto.failed");
    }
  }
}
