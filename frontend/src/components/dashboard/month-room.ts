import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";

/**
 * THE MONTH'S ROOM, in one place — the orb's level and the card's bar are two views of it.
 *
 * `room = safe_now + spent_this_month`. The designer settled that definition in
 * `SPEC/orb-maandruimte.md` ("maandruimte = veilig_nu + wat er deze maand al is uitgegeven") and
 * wrote out why it beats the two alternatives: a BUFFER denominator gives 1.00 by construction,
 * and `monthly_burn` "measures a different thing: a runway, which already has its own place in
 * the card's footer".
 *
 * WHY THIS MODULE EXISTS. The orb has computed it her way since it was built. The card computed
 * `safe_to_spend + monthly_burn` instead — a stock plus a six-month trimmed mean of flows — and
 * divided by the same `monthly_burn` to say how much of the month was used. So two surfaces on
 * one board answered the same question with different arithmetic, and the card's answer did not
 * move with what was actually spent. Measured on the live install: the card said "12% of your
 * month's room used" over a month holding € 3.415 of expenses, because € 3.225 of six-month
 * average happened to sit near the month's own total. THAT is why it survived eight months —
 * with history the two numbers look alike, and only a fresh install pulls them apart (0 against
 * € 157 on day one, where the card printed "0% used").
 *
 * One definition, one module, and the two callers read it rather than each holding a copy.
 */

/**
 * The month's room, or `null` when either term is withheld.
 *
 * WITHHELD IS NOT ZERO on both sides of this sum. `safe_to_spend` is null when a currency held
 * here has no rate, and `total_expenses_month` is null for the same reason on its own endpoint —
 * independently, since the two are computed over different windows and account sets. Coercing
 * either with `?? 0` would turn a refusal into a measurement, and a room of zero is what makes a
 * bar read "nothing left".
 */
export function monthRoom(safe: number | null, spentThisMonth: number | null): number | null {
  if (spentThisMonth === null) return null;
  return sumAmounts([safe, Math.abs(spentThisMonth)], getBaseCurrency());
}

/**
 * The share of the month's room already spent, 0-100 — the card's fill.
 *
 * `null` when the room is withheld or is not positive: a room of zero has no share, and dividing
 * by it would print a confident 0% or an Infinity. Complement of `orbLevel` by construction, so
 * the bar and the orb can never disagree on the same board.
 */
export function spentShare(safe: number | null, spentThisMonth: number | null): number | null {
  const room = monthRoom(safe, spentThisMonth);
  if (room === null || room <= 0) return null;
  return (Math.abs(spentThisMonth as number) / room) * 100;
}

/**
 * The level, from the two figures the board already carries.
 *
 * `level = safe_now / (safe_now + spent_this_month) x 100`: what is still safe out of the month's
 * room. It reconstructs her own board exactly (3401.07 / (3401.07 + 1902) = 64, where her orb
 * stands), so this is the definition she used and never wrote down.
 *
 * Kept on the orb's own contract — `undefined` in, a plain number out, zero when there is no room
 * — because the orb needs a level to draw and has a separate `gedimd` state for "nothing to stand
 * on". The card cannot use that shape: a bar drawn at 0% is a claim.
 */
export function orbLevel(safe: number | undefined, spentThisMonth: number | undefined): number {
  const s = safe ?? 0;
  const room = sumAmounts([s, Math.abs(spentThisMonth ?? 0)], getBaseCurrency()) ?? 0;
  return room > 0 ? (s / room) * 100 : 0;
}
