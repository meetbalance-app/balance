/**
 * What a donut draws, what it folds into "Other", and what it cannot draw at all.
 *
 * Pure, so each rule has a test of its own rather than a page to look at:
 *
 *   §20   "Segmenten (top 5 · 8 · alles)" and "Rest als Overig" — the reader's cap and bucket.
 *   #190  "Een segment onder 3% is niet meer af te lezen en gaat altijd in Overig — ook bij
 *         Alles." The floor is a share of the ring, so it applies before the cap and whatever
 *         the cap is.
 *   F9    "null → —". A row whose figure is missing was NOT MEASURED. The drawer used to coerce
 *         it to a zero (`?? 0`) and then drop it with the `> 0` filter — the same fate as a real
 *         zero, and a ring that silently did not add up to its own list. It is kept apart here
 *         so the legend can name it with her mark.
 */
import { byAmountThenId } from "@/lib/rank";

/** Below this share of the ring a segment cannot be read, so it never stands on its own. */
const PIE_OTHER_FLOOR_PCT = 3;

export type PieSlice<Source> = { name: string; key: string; value: number; __source: Source };

/**
 * The measured, non-zero slices largest first — and, apart, the rows that could not be measured.
 *
 * A zero is a measurement, and a zero wedge is nothing to draw; a null is not a measurement, and
 * dropping it as if it were a zero is the defect this ends. The magnitude is what the ring draws:
 * a spending datasource that returns its amounts negative still draws them as shares.
 */
export function measuredSlices<Source>(
  rows: ReadonlyArray<{ name: string; key: string; value: number | null; __source: Source }>,
): { slices: PieSlice<Source>[]; unmeasured: Array<{ name: string; key: string }> } {
  const slices: PieSlice<Source>[] = [];
  const unmeasured: Array<{ name: string; key: string }> = [];
  for (const row of rows) {
    if (row.value === null) {
      unmeasured.push({ name: row.name, key: row.key });
      continue;
    }
    const value = Math.abs(row.value);
    if (value > 0) slices.push({ name: row.name, key: row.key, value, __source: row.__source });
  }
  // `key` is the stable identity — the category id where the dataset carries one, otherwise the
  // label (#514).
  slices.sort(
    byAmountThenId(
      (item) => item.value,
      (item) => item.key,
    ),
  );
  return { slices, unmeasured };
}

/**
 * The wedges that stand on their own, and the tail that becomes "Other".
 *
 * THE FLOOR COMES FIRST. A slice under `PIE_OTHER_FLOOR_PCT` of the ring is in the tail whatever
 * the cap says — her "ook bij Alles". Then THE CAP COUNTS SEGMENTS, NOT NAMED ONES: her ring
 * carries five strokes and the fifth is Overig, so when there is a tail the head gives up its
 * last place to it. The slices arrive largest first, so the tail is always a suffix of the list.
 *
 * WITHOUT THE BUCKET THE TAIL IS DROPPED, not hidden — a reader turning it off is saying "show
 * me the big ones", and the default is on because a donut missing its tail is a whole that does
 * not add up.
 */
export function foldPieSlices<Slice extends { value: number }>(
  slices: readonly Slice[],
  segmentCap: number,
  otherBucket: boolean,
): { head: Slice[]; tail: Slice[] } {
  const total = slices.reduce((sum, slice) => sum + slice.value, 0);
  const floor = (total * PIE_OTHER_FLOOR_PCT) / 100;
  const readable = slices.filter((slice) => slice.value >= floor).length;
  const hasTail = slices.length > Math.min(segmentCap, readable);
  const headCount = hasTail && otherBucket ? Math.max(1, segmentCap - 1) : segmentCap;
  const head = slices.slice(0, Math.min(headCount, readable));
  return { head, tail: otherBucket ? slices.slice(head.length) : [] };
}
