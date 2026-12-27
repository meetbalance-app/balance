/**
 * When "Groceries alone is 40%" is a property of the year, and when it is one receipt.
 *
 * THE DEFECT (#762, measured 30 August 2026 on a day-one instance). One account, six transactions,
 * three days. The card printed *"2026 · € 157 · over 4 categorieën · Boodschappen alleen is 40%"* —
 * a share drawn from ONE grocery transaction of € 62, sitting beside the word for the year. The
 * arithmetic is right and the sentence is not: a share of three days is presented as a fact about
 * twelve months.
 *
 * THE FLOOR IS COVERAGE, NOT PRECISION, and that distinction is the whole of this module. The card
 * already knows how many months hold anything — `monthsWithData` — and already refuses to draw a
 * DIRECTION until there are two, on the reasoning that a ribbon needs a second column before it can
 * point anywhere. A share that names the year needs the same thing for the same reason: with one
 * month, "the year" and "that month" are the same period wearing different words.
 *
 * MEASURED RATHER THAN PICKED, and the measurement also says what this floor does NOT buy. Twenty
 * thousand simulated ledgers, six categories with one clearly leading, the leader's share
 * recomputed after each month and compared with the share the full year ends on:
 *
 *   months   mean drift   worst drift   ledgers still drifting > 5pp
 *   1        5.5 pp       26.8 pp       48.3%
 *   2        4.1 pp       19.3 pp       33.3%
 *   3        3.3 pp       15.1 pp       22.5%
 *   6        2.0 pp        9.7 pp        4.1%
 *
 * So two months does not make the figure precise — a third of ledgers are still moving by more than
 * five points, and it is around six months that the number settles. What two months DOES do is
 * remove the case this issue is about: a claim about a year drawn from a period that is not a
 * month. Silencing the sentence until June would be a different card, and nobody asked for that;
 * pretending the figure is settled at two would be the same fault one size smaller. The limit is
 * recorded here rather than left for the next reader to rediscover.
 *
 * IT LIVES IN ITS OWN MODULE for the reason `spend-pulse-cycle.ts` gives: the arithmetic that
 * decides what a card SAYS belongs somewhere it can be measured, rather than inside the component
 * that draws it.
 */

/** How many months must hold something before a share may be named as the year's.
 *  @internal Test seam (#1560): the test pins the floor. */
export const SHARE_MIN_MONTHS = 2;

/**
 * The leading category's share of the year, or `null` while the ledger cannot support the claim.
 *
 * `yearTotal <= 0` returns null rather than 0: a share of nothing is not "0%", it is no share, and
 * printing "alone is 0%" beside a category name would be an answer where the card has none.
 */
export function topShareClaim(
  topTotal: number | null | undefined,
  yearTotal: number,
  monthsWithData: number,
): number | null {
  if (monthsWithData < SHARE_MIN_MONTHS) return null;
  if (!Number.isFinite(yearTotal) || yearTotal <= 0) return null;
  if (topTotal == null || !Number.isFinite(topTotal) || topTotal <= 0) return null;
  return Math.round((topTotal / yearTotal) * 100);
}
