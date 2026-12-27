/**
 * WHAT A PHONE SCREEN MAY DRAW FROM A READ (#1788).
 *
 * `data ?? []` cannot tell three cases apart: nothing answered yet, an answer with no rows, and a
 * read that failed. Measured on the phone at 390 px against a server that answered badly
 * (`e2e/bad-api-answers.spec.ts`): failed reads drew first-run sentences, zero counts and "€0",
 * and a list answered as an object took the whole shell down at its first `.filter`.
 *
 * These keep an answer only when it has the shape the screen reads, and say `failed` when the read
 * failed or the answer had another shape. A failed read is drawn as empty under the screen's error
 * sentence, never as a first-run sentence or a zero. Before the first answer nothing has failed.
 */

/** One empty list for every unreadable answer, so a memo keyed on the rows stays put. */
const NO_ROWS = Object.freeze([]) as never[];

interface Read<D> {
  data?: D;
  isError: boolean;
}

/**
 * A list answer: its rows, or none with `failed`. `pick` takes the list out of an object answer
 * (`board.items`); without it the answer itself is the list.
 */
export function readList<D, T = D extends readonly (infer R)[] ? R : never>(
  query: Read<D>,
  pick?: (data: D) => readonly T[] | null | undefined,
): { rows: T[]; failed: boolean } {
  const { data, isError } = query;
  if (data === undefined) return { rows: NO_ROWS, failed: isError };
  const list: unknown = pick && data !== null ? pick(data) : data;
  return Array.isArray(list)
    ? { rows: list as T[], failed: isError }
    : { rows: NO_ROWS, failed: true };
}

/** An object answer: the record, or none with `failed` when it answered a list or a scalar. */
export function readRecord<D>(query: Read<D>): { value: D | undefined; failed: boolean } {
  const { data, isError } = query;
  if (data === undefined) return { value: undefined, failed: isError };
  return typeof data === "object" && data !== null && !Array.isArray(data)
    ? { value: data, failed: isError }
    : { value: undefined, failed: true };
}
