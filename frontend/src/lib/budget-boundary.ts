/**
 * One definition of "over budget", because two screens disagreed about it (#459, #532).
 *
 * At exactly 100% a budget is SPENT, not overspent: only what goes past the ceiling turns. The
 * desktop card was corrected to that in #459 and the phone was not, so one figure read Over
 * budget in the hand and within budget on the large screen, on the same day.
 *
 * SINCE #1255 THE WORD IS THE BOARD'S. Both screens read the envelope rows of the budget board,
 * and the board's red is pinned to one figure: the envelope's own available below zero
 * (`available = opening + budgeted − spent`, net of refunds, the whole branch). A percentage
 * cannot carry that — an envelope with nothing assigned and one booking on it is over with a
 * ceiling of zero, where any percentage reads 0 — so the helper takes the available amount and
 * nobody computes "over" from a bar's width again. Half a cent is the floor, as on the board and
 * in every test of it; a null available (a figure the server withheld) is not over. The
 * near-the-ceiling threshold is deliberately NOT here: the phone lights it at 80 and the desktop
 * at 90, which is a decision of hers about a small screen and not a disagreement to be resolved.
 */
export function isOverEnvelope(available: number | null | undefined): boolean {
  return available != null && available < -0.005;
}
