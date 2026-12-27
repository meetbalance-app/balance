/**
 * What moved an account this period, split three ways (#556).
 *
 * ═══ THREE TERMS, NOT TWO — AND THAT IS DELIBERATE ═══
 *
 * The Reports cashflow anatomy has TWO terms, income and expenses, and drops internal transfers
 * entirely: a transfer between your own accounts does not leave the household, so counting it
 * would double a movement that never happened. That is right for the question Reports asks.
 *
 * THIS ASKS A DIFFERENT QUESTION. It asks what moved THIS ACCOUNT — and €562 to your own savings
 * left this account exactly as hard as a payment to a shop did. Drop it and the three terms no
 * longer explain the balance the reader is looking at; fold it into Uitgaven and the one
 * distinction the block exists to make is gone.
 *
 * **So this is not an inconsistency with the Reports anatomy and must not be "fixed" into one.**
 * The designer wrote that sentence into the build prompt herself, on 2026-08-24, because the next
 * person to read the two side by side will see two definitions and reach for the tidier one. The
 * tidier one is wrong here. Two questions, two answers.
 *
 * ═══ SUMMED ON THE SERVER (#1850) ═══
 *
 * The three terms and their signed net come from `GET /accounts/{id}/flows`, each currency's total
 * converted once into the base, over every row of the period rather than one page of the list.
 * What stays here is the order of the largest movements, which reads the rows as they are.
 *
 * ═══ WHAT THIS IS NOT ═══
 *
 * It is the period's TRANSACTION sum, not the balance movement. A balance can move without a
 * transaction — an edited balance writes an `AccountBalanceAdjustment`, and the transfer matcher
 * adjusts a manual counterparty account directly. The reconcile panel two blocks down on the same
 * card exists precisely because stored and derived disagree. This block never claims to explain
 * the balance; it explains the transactions.
 */

/** Only the field this order reads — so a test does not have to build a whole transaction. */
export interface MovementRow {
  amount: number;
}

/**
 * NaN fails every comparison, and `sort` with a NaN comparator leaves the array in an arbitrary
 * state that looks sorted: an amount that is not a figure sorts last.
 */
function magnitude(value: number): number {
  return Number.isFinite(value) ? Math.abs(value) : -1;
}

/** Biggest first by magnitude, internal legs included — they moved this account too. */
export function largestMovements<T extends MovementRow>(rows: readonly T[], topN = 3): T[] {
  return [...rows].sort((a, b) => magnitude(b.amount) - magnitude(a.amount)).slice(0, topN);
}
