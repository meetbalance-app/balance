/**
 * The comparator behind every ranked-and-truncated list (#514).
 *
 * The rule these tests pin is not "it sorts descending" — every comparator in the app already did
 * that. It is that the ANSWER DOES NOT DEPEND ON THE INPUT'S ORDER, which is the property a stable
 * sort on a single money field does not have and the reason a tie was being settled by a
 * `GROUP BY` nobody wrote an `ORDER BY` for.
 */
import { describe, expect, it } from "vitest";

import { byAmountThenId } from "./rank";

type Row = { id: string; total: number };

const rank = byAmountThenId<Row>(
  (row) => row.total,
  (row) => row.id,
);

/** Ids and totals run in opposite directions, so confusing the two cannot pass by coincidence. */
const CORPUS: Row[] = [
  { id: "c_1", total: 100 },
  { id: "c_2", total: 100 },
  { id: "c_3", total: 100 },
  { id: "c_4", total: 250 },
];

/** Every permutation of a four-row corpus — 24 of them, so "it survived one reversal" is not the
 *  claim. A comparator that is not a total order fails somewhere in here even when it survives a
 *  single reversal, which is the failure a reversal-only test is blind to. */
function permutations<T>(rows: T[]): T[][] {
  if (rows.length <= 1) return [rows];
  return rows.flatMap((row, index) =>
    permutations([...rows.slice(0, index), ...rows.slice(index + 1)]).map((rest) => [row, ...rest]),
  );
}

describe("byAmountThenId", () => {
  it("ranks on the amount, largest first", () => {
    expect([...CORPUS].sort(rank).map((r) => r.id)).toEqual(["c_4", "c_1", "c_2", "c_3"]);
  });

  it("gives one answer for all 24 orderings of the same rows", () => {
    const orderings = permutations(CORPUS);
    expect(orderings).toHaveLength(24);
    const answers = new Set(
      orderings.map((rows) =>
        [...rows]
          .sort(rank)
          .map((r) => r.id)
          .join(),
      ),
    );
    expect(
      [...answers],
      "an ordering nobody chose is not an answer: every permutation must rank identically",
    ).toEqual(["c_4,c_1,c_2,c_3"]);
  });

  it("puts an unmeasurable total in a stated place instead of leaving it where it fell", () => {
    /* `b.total - a.total` returns NaN here, which the sort engine reads as "these two are equal"
       — so the row keeps whatever position the input gave it, which is the whole defect wearing a
       different hat. Both `>` and `<` are false against a NaN, so it falls through to the id. */
    const withNaN: Row[] = [
      { id: "c_b", total: Number.NaN },
      { id: "c_a", total: Number.NaN },
    ];
    expect([...withNaN].sort(rank).map((r) => r.id)).toEqual(["c_a", "c_b"]);
    expect(
      [...withNaN]
        .reverse()
        .sort(rank)
        .map((r) => r.id),
    ).toEqual(["c_a", "c_b"]);
  });

  it("breaks the tie on code points and not on the runtime's locale", () => {
    /* `localeCompare()` with no locale argument reads the runtime's default, which is environment
       state — it would swap one implicit ordering for another, on a machine the author never ran.
       Under `en`, `"Z".localeCompare("a")` is 1; by code point "Z" (90) precedes "a" (97). */
    const mixed: Row[] = [
      { id: "a_lower", total: 10 },
      { id: "Z_upper", total: 10 },
    ];
    expect([...mixed].sort(rank).map((r) => r.id)).toEqual(["Z_upper", "a_lower"]);
  });

  it("accepts a composite identity, for rows whose identity is not one field", () => {
    type Flow = { source: string; target: string; value: number };
    const flows: Flow[] = [
      { source: "Rent", target: "Home", value: 50 },
      { source: "Rent", target: "Away", value: 50 },
    ];
    const byFlow = byAmountThenId<Flow>(
      (f) => f.value,
      (f) => `${f.source}::${f.target}`,
    );
    expect([...flows].sort(byFlow).map((f) => f.target)).toEqual(["Away", "Home"]);
    expect(
      [...flows]
        .reverse()
        .sort(byFlow)
        .map((f) => f.target),
    ).toEqual(["Away", "Home"]);
  });
});
