/**
 * The CSV export asks for what the list asks for (#2753).
 *
 * The table hands the export its own filter, and the backend now reads every filter of it the way
 * the list does. This pins the other half: the export's URL carries the list's query, built by the
 * same code, so the two requests cannot drift apart.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, transactionsExportUrl } from "./api";
import type { TransactionFilter } from "./types";

afterEach(() => vi.unstubAllGlobals());

function listQuery(filter: TransactionFilter): string {
  const urls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      urls.push(url);
      return new Promise<Response>(() => {});
    }),
  );
  void api.transactions.list(filter);
  expect(urls).toHaveLength(1);
  return new URL(urls[0]!).search;
}

describe("transactionsExportUrl", () => {
  it("sends the list's query, every filter of it, to the export", () => {
    const filter: TransactionFilter = {
      from_date: "2026-05-01",
      to_date: "2026-05-31",
      account_ids: ["acc_a", "acc_b"],
      exclude_internal: true,
      exclude_excluded_categories: true,
      kpi_scope: true,
      only_subscriptions: true,
      only_fixed_costs: true,
      merged_only: true,
      import_run_ids: ["run_a", "run_b"],
      import_source: "statement_import",
      tags: ["work"],
      search: undefined,
    };

    const exported = new URL(transactionsExportUrl(filter));

    expect(exported.pathname).toBe("/api/v1/transactions/export");
    expect(exported.search).toBe(listQuery(filter));
    expect(exported.searchParams.get("only_subscriptions")).toBe("true");
    expect(exported.searchParams.get("import_run_ids")).toBe("run_a,run_b");
    expect(exported.searchParams.has("search")).toBe(false);
  });
});
