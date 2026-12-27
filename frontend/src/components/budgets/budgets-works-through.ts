"use client";

import { monthState, shiftMonthKey } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { useT } from "@/lib/i18n/context";

/**
 * What a change to a month that has already been says about itself — her §9, point 4.
 *
 * THE REACH IS IN THE PILL AND NOWHERE ELSE, and that is her ruling in her own words: *"Geen
 * dialoog, geen banner, geen tweede bevestiging: een correctie is niet gevaarlijk, hij is alleen
 * ruimer dan de lezer misschien denkt — en dat is precies wat een pil kan zeggen."* So this is a
 * clause appended to the sentence a pill already carries, never a warning of its own.
 *
 * WHY IT NAMES A STARTING MONTH RATHER THAN A LIST, and this is the one place it departs from her
 * drawing. Hers reads *"september en oktober zijn herrekend"*, which is the whole truth on a board
 * of three months. Under a running balance it is not: `opening(M) = max(available(M−1), 0)`, so a
 * euro moved in August moves September's opening, which moves October's, and so on with no end —
 * a list of two would be naming the part of an unbounded chain that happens to be drawn. Naming
 * where the recomputation STARTS is both concrete and complete. The question is out to her.
 *
 * ONLY A PAST MONTH SAYS IT. A change to the running month reaches forward too, but a reader
 * assigning this month's money is not being told anything they did not expect; the clause exists
 * for the reader who paged back and might not know how far the change travels.
 *
 * AND THE TEST IS ON THE MONEY, NEVER ON THE NAME OF THE HANDLING — her correction of 10 September
 * 2026, and it is why this takes an AMOUNT rather than being called from a list of the actions
 * that deserve it: *"Een handeling krijgt de bereikzin zodra er geld door verschuift — ongeacht of
 * dat het doel van de handeling was. (…) Zet de toets op het geld en niet op de naam van de
 * handeling, dan hoeft deze lijst nooit meer bij."*
 *
 * Her §9 read *"elke handeling"* and that was too literal: a rename recomputes nothing, and a pill
 * saying otherwise would be false. But the first reading was too narrow the other way — putting an
 * envelope aside takes its balance off the board, and deleting one releases it, so both move money
 * out of every month that follows without either of them being called a money action. Every caller
 * hands over what it moved; below half a cent nothing moved, which is the same floor the rest of
 * the screen uses (ADR-0003).
 */
export function useWorksThrough(
  monthKey: string,
): (message: string, moves: number | null) => string {
  const t = useT();
  return (message: string, moves: number | null) => {
    if (moves === null || !Number.isFinite(moves) || Math.abs(moves) < 0.005) return message;
    if (monthState(monthKey, installationToday()) !== "past") return message;
    const next = shiftMonthKey(monthKey, 1);
    const month = new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(
      new Date(Number(next.slice(0, 4)), Number(next.slice(5, 7)) - 1, 1),
    );
    return `${message} · ${t("budgets.pill.worksThrough", { month })}`;
  };
}
