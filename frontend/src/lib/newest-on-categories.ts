import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { PaginatedTransactions, TransactionFilter } from "@/lib/types";

/** The list's order of two ids: their UTF-8 bytes, which is the order of their code points, on
 *  SQLite and on PostgreSQL alike (`byte_order`, #2924). A plain `<` compares UTF-16 units, which
 *  puts a character past U+FFFF before one between U+E000 and U+FFFF. */
function byCodePoint(a: string, b: string): number {
  const left = [...a];
  const right = [...b];
  for (let at = 0; at < Math.min(left.length, right.length); at++) {
    const diff = left[at]!.codePointAt(0)! - right[at]!.codePointAt(0)!;
    if (diff !== 0) return diff;
  }
  return left.length - right.length;
}

/** The category ids one request names. The list takes as many as a category list holds (#2924);
 *  a hundred keep the request line far under the 16 KB a server reads of it.
 *  @internal Test seam: the tests build their id lists around it, so a change of the cap moves them. */
export const MAX_FILTER_IDS = 100;

/**
 * The newest page of the rows on a set of categories however many it holds (#2904).
 *
 * The list answered 422 to more than a hundred category ids, and an envelope whose branch held
 * more printed "Transactions (0)" under a real Spent. Past `MAX_FILTER_IDS` the ids are asked for
 * a hundred at a time and the newest `page_size` rows of the answers are the
 * page, in the list's own order (booking date, then id, newest first). A split row filed in two of
 * the groups comes back from both and is kept once. Only the rows are merged: `total` and `pages`
 * count the rows kept, not every row the categories hold.
 */
export function useNewestOnCategories(
  filter: TransactionFilter & { category_ids: string[]; sort_by: "booking_date"; sort_dir: "desc" },
  enabled = true,
) {
  return useQuery({
    queryKey: ["transactions", filter],
    queryFn: async (): Promise<PaginatedTransactions> => {
      const ids = filter.category_ids;
      if (ids.length <= MAX_FILTER_IDS) return api.transactions.list(filter);
      const groups: string[][] = [];
      for (let at = 0; at < ids.length; at += MAX_FILTER_IDS) {
        groups.push(ids.slice(at, at + MAX_FILTER_IDS));
      }
      const pages = await Promise.all(
        groups.map((group) => api.transactions.list({ ...filter, category_ids: group, page: 1 })),
      );
      const byId = new Map(pages.flatMap((page) => page.items).map((row) => [row.id, row]));
      const size = filter.page_size ?? pages[0]?.page_size ?? 50;
      const items = [...byId.values()]
        .sort((a, b) =>
          a.booking_date !== b.booking_date
            ? a.booking_date < b.booking_date
              ? 1
              : -1
            : -byCodePoint(a.id, b.id),
        )
        .slice(0, size);
      return { ...pages[0]!, items, total: items.length, page: 1, page_size: size, pages: 1 };
    },
    enabled,
  });
}
