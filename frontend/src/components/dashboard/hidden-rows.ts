import { api } from "@/lib/api";
import type { TransactionFilter, TransactionRead } from "@/lib/types";

/* THE HIDDEN TAB'S GROUP ACTIONS (#1546): "put back all" of an import or of a filter, and its Undo.
   The tab shows a page at a time, so what a group action touches is gathered from the server by
   the same filter, never read off the rows that happen to be loaded. The list takes a thousand rows
   per page. Each action is one call (#1597): the routes take as many ids as one import writes,
   where the restore took a hundred per call and the Undo sent one call per row. */

const GATHER_PAGE = 1000;
const IDS_PER_CALL = 10_000;

function chunks<T>(items: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
  return out;
}

/** Every hidden row the filter covers, all pages of it. */
export async function hiddenRowsFor(filter: TransactionFilter): Promise<TransactionRead[]> {
  const rows: TransactionRead[] = [];
  for (let page = 1; ; page++) {
    const res = await api.transactions.list({
      ...filter,
      merged_only: true,
      // A hidden transfer is a hidden row: the list leaves transfers out unless told not to.
      exclude_internal: false,
      page,
      page_size: GATHER_PAGE,
    });
    rows.push(...res.items);
    if (page >= res.pages || res.items.length === 0) return rows;
  }
}

/** Put these rows back in one call; answers how many the server restored. */
export async function putBack(ids: string[]): Promise<number> {
  let restored = 0;
  for (const part of chunks(ids, IDS_PER_CALL)) {
    restored += (await api.transactions.unmergeDuplicates(part)).restored;
  }
  return restored;
}

/** The Undo of a group put-back, in one call: each row hidden again the way it was. A row that
 *  stood behind another goes back behind that row; a row that was its own survivor is hidden
 *  again. A row the server cannot put back behind its survivor (hidden since, say) stays visible,
 *  which is the safe side, and the rest still go back. */
export async function hideAgain(rows: TransactionRead[]): Promise<void> {
  const back: { id: string; duplicate_of_id: string }[] = [];
  for (const row of rows) {
    if (row.duplicate_of_id) back.push({ id: row.id, duplicate_of_id: row.duplicate_of_id });
  }
  for (const part of chunks(back, IDS_PER_CALL)) {
    await api.transactions.hideAgain(part).catch(() => undefined);
  }
}
