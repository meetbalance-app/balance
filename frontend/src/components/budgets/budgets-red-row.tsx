"use client";

import { useState } from "react";

import { cn, formatEur } from "@/lib/utils";
import { useAdjustEnvelopeBudget, useAllocateEnvelopeBudget } from "@/hooks/use-api";
import { useWorksThrough } from "@/components/budgets/budgets-works-through";
import { refusalKey } from "@/components/budgets/budgets-refusal";
import { useT } from "@/lib/i18n/context";
import { useUndoToast } from "@/components/ui/undo-toast";

/** One envelope standing below zero, with its shortfall as a POSITIVE number. */
export interface RedEnvelope {
  categoryId: string;
  name: string;
  shortfall: number;
}

type RowState = "red" | "covered" | "clear";

/**
 * The red-envelope line — the lower half of her §3, under a hairline inside the answer card.
 *
 * THREE SENTENCES AND ONE ORDER, read off her drawing's own `roodZin`/`roodKnop` rather than
 * paraphrased: anything actually in the red, then what you just covered, then the resting state.
 * Red beats covered on purpose — covering one envelope while another is still under water must not
 * report the month as handled.
 *
 * A PAST MONTH HAS NO SENTENCE OF ITS OWN, and there used to be a fourth for it. It read *"X closed
 * in the red"*, which was the close narrating itself; her §3 of 9 September strikes it — *"een
 * voorbije maand krijgt gewoon de chip die bij zijn stand hoort"* — so a month that has been is
 * read for what it holds, exactly like the one that is running.
 *
 * WHY THIS ROW EXISTS AT ALL, and it is the reason it is not a duplicate of the chip above it:
 * the chip reports the POOL and this line reports the ENVELOPES, and her ladder deliberately lets
 * the chip say "over-allocated" while this line names the envelope that is short. Two true things
 * about one month, each in the place a reader can act on it.
 *
 * THE ACTION IS AN ALLOCATION, NOT NEW MONEY MATH. "Cover from Ready to assign" posts the
 * shortfall to the envelope through the allocate endpoint that has existed since A2, and undo
 * posts the same figure back as a signed adjustment. Ready-to-assign is `income − budgeted + …`,
 * so raising `budgeted` is exactly what takes the money out of the pool — there is no second
 * ledger to keep in step and nothing here rounds, compares or re-derives a money figure.
 *
 * COVERING MAY PUSH THE POOL BELOW ZERO and that is allowed. Her "never more than what is left"
 * clause is written against auto-assign (§6), not against this button: a reader who presses it has
 * asked for the envelope to be whole, and the chip above will then say over-allocated, which is
 * true and is the thing they need to see. Refusing would be the screen deciding for them.
 *
 * THE CLEAR STATE CARRIES NO BUTTON YET, and that is deliberate rather than missing. Hers puts
 * "Move money" on it, which opens the envelope detail (her step 4). A button that cannot do the
 * thing its label promises is worse than a sentence on its own — so that state is the sentence,
 * and the button arrives with the screen it opens.
 */
export function BudgetsRedRow({ red, monthKey }: { red: RedEnvelope[]; monthKey: string }) {
  const t = useT();
  /**
   * THE CARD'S OWN TITLE, READ RATHER THAN RESTATED.
   *
   * This line sits forty pixels under the card it names, and when the two disagree a reader cannot
   * connect them. Written out in English it drifted in four languages on the first translation run
   * — German offered `"Zuzuweisen"` against the card's `Bereit zum Zuweisen`, French `Prêt à
   * affecter` against `Prêt à assigner` — so the term is interpolated from the one key that owns
   * it, the way `figures.explain` already takes its subject's own title.
   */
  const pool = t("settingsEnvelopes.readyToAssign");
  const showUndo = useUndoToast();
  /* A CHANGE TO A MONTH THAT HAS BEEN SAYS HOW FAR IT REACHES — her §9, point 4, in the pill. */
  const worksThrough = useWorksThrough(monthKey);
  const allocate = useAllocateEnvelopeBudget();
  const adjust = useAdjustEnvelopeBudget();
  /**
   * What THIS session covered, so the row can say so after the board has stopped reporting red.
   *
   * BOTH MEMORIES CARRY THE MONTH THEY WERE MADE IN, and they are read through it rather than
   * cleared when the month changes. Paging the head must never carry "you covered Clothing" onto a
   * month where nothing was covered — and stamping the month makes that impossible by
   * construction, where resetting in an effect would make it a render late.
   */
  const [done, setDone] = useState<{ month: string; items: RedEnvelope[] } | null>(null);
  const [failure, setFailure] = useState<{ month: string; why: string | null } | null>(null);
  const covered = done && done.month === monthKey ? done.items : null;
  const failed = failure?.month === monthKey ? failure : null;
  const busy = allocate.isPending || adjust.isPending;

  /**
   * WHAT WAS JUST COVERED IS NOT STILL RED, even while the board is on its way back.
   *
   * The list comes from a query that refetches after the posting lands, so for a moment the parent
   * is still handing over the envelope that was just made whole. Without this the row keeps its
   * Cover button pointed at it and a second press allocates the shortfall twice — the reader is
   * given a control that is wrong about money for as long as a round trip takes.
   */
  const settled = new Set((covered ?? []).map((e) => e.categoryId));
  const stillRed = red.filter((e) => !settled.has(e.categoryId));

  const state: RowState =
    stillRed.length > 0 ? "red" : covered && covered.length > 0 ? "covered" : "clear";

  return (
    <div className="mt-[18px] border-t border-border-soft pt-[14px]">
      <div className="flex flex-wrap items-center justify-between gap-[12px]">
        <div className="flex min-w-0 items-center gap-[9px]">
          <span
            className={cn(
              "h-[8px] w-[8px] flex-none rounded-full",
              state === "red" ? "bg-expense" : "bg-income",
            )}
            aria-hidden
          />
          <span className="text-[13px] text-text-primary">{sentence()}</span>
        </div>
        {state === "red" && (
          <button type="button" className="btn-ghost" disabled={busy} onClick={() => void cover()}>
            {t("budgets.red.cover", { pool })}
          </button>
        )}
        {state === "covered" && (
          <button
            type="button"
            className="btn-ghost"
            disabled={busy}
            onClick={() => void undoCover(covered!)}
          >
            {t("common.undo")}
          </button>
        )}
      </div>
      {failed && (
        <p role="alert" className="mt-[8px] text-[11.5px] text-expense-text">
          {t("budgets.red.failed")}
          {failed.why && ` ${t(failed.why)}`}
        </p>
      )}
    </div>
  );

  function sentence(): string {
    if (state === "red") {
      /* ONE NAME OR NONE — her §3 of 11 September 2026: "de rode-envelopregel noemt nooit meer dan
         één envelopnaam; bij twee of meer draagt hij de som." It used to join one clause per
         envelope with a middle dot, on the reasoning that a name left out is an envelope the
         reader is not told about. Her ruling reverses that, and the covered sentence below has
         always had the shape she now asks for here — so the two halves of this row finally speak
         the same way. What a reader loses is a list they can read on the board itself, two
         centimetres above; what they gain is a line that does not grow past its row. */
      const only = stillRed.length === 1 ? stillRed[0] : undefined;
      if (only)
        return t("budgets.red.isAt", {
          name: only.name,
          amount: formatEur(-only.shortfall, "row"),
        });
      const short = stillRed.reduce((sum, e) => sum + e.shortfall, 0);
      return t("budgets.red.areAt", {
        count: stillRed.length,
        amount: formatEur(-short, "row"),
      });
    }
    if (state === "covered") return coveredSentence(covered!);
    return t("budgets.red.clear");
  }

  function coveredSentence(items: RedEnvelope[]): string {
    const total = items.reduce((sum, e) => sum + e.shortfall, 0);
    const only = items.length === 1 ? items[0] : undefined;
    return only
      ? t("budgets.red.coveredOne", { name: only.name, amount: formatEur(total, "row"), pool })
      : t("budgets.red.coveredMany", {
          count: items.length,
          amount: formatEur(total, "row"),
          pool,
        });
  }

  /**
   * ONE POSTING PER ENVELOPE, IN SEQUENCE, and the sequence is what makes a half-failure legible:
   * whatever landed stays landed, the board refetches, and the row falls back to naming the
   * envelopes that are still short. Firing them together would leave the same partial state with
   * no order to report it in.
   */
  async function cover() {
    if (busy) return;
    const targets = stillRed;
    setFailure(null);
    try {
      for (const e of targets) {
        await allocate.mutateAsync({
          month_key: monthKey,
          category_id: e.categoryId,
          amount: e.shortfall,
        });
      }
    } catch (err) {
      setFailure({ month: monthKey, why: refusalKey(err) ?? null });
      return;
    }
    setDone({ month: monthKey, items: targets });
    // R14: it happened, and here is the way back. No confirmation first — this is reversible.
    showUndo({
      message: worksThrough(
        coveredSentence(targets),
        targets.reduce((sum, e) => sum + e.shortfall, 0),
      ),
      onUndo: () => void undoCover(targets),
    });
  }

  async function undoCover(targets: RedEnvelope[]) {
    if (busy) return;
    setFailure(null);
    try {
      for (const e of targets) {
        await adjust.mutateAsync({
          month_key: monthKey,
          category_id: e.categoryId,
          amount: -e.shortfall,
        });
      }
    } catch (err) {
      setFailure({ month: monthKey, why: refusalKey(err) ?? null });
      return;
    }
    setDone(null);
  }
}
