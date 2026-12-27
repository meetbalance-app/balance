import { api } from "@/lib/api";

/**
 * EVERY ROW ON AN ACCOUNT, the number the account's delete takes along and its hide keeps. The
 * list's own defaults leave out the transfers between your own accounts and every hidden row (a
 * merged duplicate, a row hidden on its own), and the delete erases those too: counted by the list
 * alone, the "cannot be undone" line understated what went, and said no number at all when every
 * row was a transfer. The listed rows with the transfers, plus the hidden ones.
 */
export async function rowsOnAccount(accountId: string): Promise<number> {
  const [listed, hidden] = await Promise.all([
    api.transactions.list({ account_ids: [accountId], exclude_internal: false, page_size: 1 }),
    api.transactions.list({
      account_ids: [accountId],
      merged_only: true,
      exclude_internal: false,
      page_size: 1,
    }),
  ]);
  return listed.total + hidden.total;
}
