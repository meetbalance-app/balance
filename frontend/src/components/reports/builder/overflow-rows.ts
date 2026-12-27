/**
 * How much of a block does not fit the box the reader gave it (#688, her `3c`).
 *
 * TWO DIFFERENT OMISSIONS, AND THEY MUST NEVER SHARE A SENTENCE. The printed page already names one
 * of them: `+N more` counts rows the DATASOURCE did not hand over, because the resolver stopped at
 * its row limit. Making the block taller does not bring those back — they are not in the payload.
 *
 * This is the other one. The block's slot is 2..7 rows of 58px, chosen by whoever dragged the
 * corner, and content taller than that box is simply out of view. Her sentence for it names the
 * remedy, which is the whole difference: "+12 rijen niet zichtbaar · maak dit blok hoger".
 *
 * MEASURED FROM THE CONTENT, NOT FROM THE SCROLL. The box scrolls (nothing is lost since #689), so
 * "what is visible" changes while the reader looks at it. The claim on the block is about the box
 * being too short for the block, which is a property of the two heights and not of scroll position
 * — hence `scrollTop` folded back in below.
 */

/** Rows, in every shape the renderer draws them.
 *
 * `[data-statement-row]` used to stand here and matched NOTHING: the statement renderer emits
 * `data-statement-kind` on plain divs, and the one place in the repository carrying the old name
 * was this line. So the block shape the count was written for — a statement, which three of the
 * shipped presets lead with — could never be counted, and fell to the sentence without a number.
 * Found in review; the fixture in the test had been built from `<tbody><tr>` only, so the dead
 * clause was invisible to its own gate. */
const ROW_SELECTOR = "tbody tr, [data-statement-kind], li";

/** PURE. How many of these rows start below the fold. Layout is the caller's problem.
 *  @internal Test seam (#1560): tested without a layout engine. */
export function rowsBelowTheFold(visibleHeight: number, contentTops: number[]): number {
  if (visibleHeight <= 0) return 0;
  return contentTops.filter((top) => top >= visibleHeight - 1).length;
}

export type HiddenContent = { clipped: boolean; rows: number | null };

/** The element that is actually overflowing: the box, or a descendant that scrolls inside it.
 *
 * NOT ALWAYS THE BOX. Every visualization returns an `h-full` child that takes the box's height and
 * absorbs its own overflow — the table shell scrolls, the statement shell scrolls — so the outer
 * box measures `scrollHeight === clientHeight` and reports that everything fits while the content
 * is plainly cut off. Review caught it before a reader did; the two gates could not, one having
 * mocked the measurement away and the other having built its own DOM.
 */
function overflowingElement(box: HTMLElement): HTMLElement | null {
  if (box.scrollHeight > box.clientHeight + 1) return box;
  for (const node of Array.from(box.querySelectorAll<HTMLElement>("*"))) {
    if (node.scrollHeight > node.clientHeight + 1) return node;
  }
  return null;
}

/** Reads the live box. Returns `rows: null` when the content has no rows to count — a chart. */
export function measureHiddenContent(box: HTMLElement): HiddenContent {
  const scroller = overflowingElement(box);
  if (!scroller) return { clipped: false, rows: null };
  const top = scroller.getBoundingClientRect().top;
  const tops = Array.from(scroller.querySelectorAll(ROW_SELECTOR)).map(
    (row) => row.getBoundingClientRect().top - top + scroller.scrollTop,
  );
  const rows = rowsBelowTheFold(scroller.clientHeight, tops);
  return { clipped: true, rows: rows > 0 ? rows : null };
}
