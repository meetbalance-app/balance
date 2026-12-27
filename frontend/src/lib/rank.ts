/**
 * A ranking that states its own tiebreak (#514).
 *
 * `sort` is stable in every engine the app runs on, so `.sort((a, b) => b.total - a.total)` does
 * not leave two equal rows unordered — it leaves them in the order they arrived in. When the list
 * is then truncated (`slice(0, 6)`, `[0]`) that arrival order decides which category a reader is
 * shown, and the arrival order came from a `GROUP BY` with no `ORDER BY`. Nobody chose it, and it
 * moves when an index is added or an engine is upgraded.
 *
 * THE TIEBREAK IS THE CATEGORY ID AND NOT THE NAME, which reads better and was the first answer.
 * `/dashboard/categories` already ties on the id, and two surfaces showing one ranking have to
 * break a tie the same way. The id is also the only key that CAN be shared: a curated category's
 * name is resolved through `categoryNames.<id>`, so "alphabetical" is a different order on a
 * Dutch screen than in the response the server sent.
 *
 * WHY THIS MODULE IS NOT ON THE FRONTEND MONEY GUARD'S LIST. It compares money and never computes
 * with it — there is deliberately no subtraction below, so there is no figure here to be wrong.
 * The comparison form is also what gives an unmeasurable total a stated answer: `b - a` on a NaN
 * returns NaN, which the sort engine reads as "equal" and which therefore reintroduces exactly
 * the arrival-order dependence this module exists to remove. Both `>` and `<` are false against a
 * NaN, so such a row falls through to its identity instead.
 */

/**
 * Largest amount first; ties broken on a stable identity, ascending.
 *
 * @param amount   the money field being ranked on
 * @param identity the row's identity — a category id, a label, or a composite key. It must be
 *                 unique per row, or the tie is not actually broken.
 */
export function byAmountThenId<T>(
  amount: (row: T) => number,
  identity: (row: T) => string,
): (a: T, b: T) => number {
  return (a, b) => {
    const left = amount(a);
    const right = amount(b);
    if (left > right) return -1;
    if (left < right) return 1;
    const leftId = identity(a);
    const rightId = identity(b);
    if (leftId < rightId) return -1;
    if (leftId > rightId) return 1;
    return 0;
  };
}
