/**
 * The summary asks for what the list asks for (#2762).
 *
 * The backend now reads every filter of the summary the way the list reads it. This pins the other
 * half: the summary's request carries the list's query, every filter of it, so the totals cannot
 * describe other rows than the ones the list shows.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";
import type { TransactionFilter } from "./types";

afterEach(() => vi.unstubAllGlobals());

function query(read: () => Promise<unknown>): URL {
  const urls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      urls.push(url);
      return new Promise<Response>(() => {});
    }),
  );
  void read();
  expect(urls).toHaveLength(1);
  return new URL(urls[0]!);
}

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

describe("api.transactions.summary", () => {
  it("sends the list's query, every filter of it, to the summary", () => {
    const listed = query(() => api.transactions.list(filter));
    const summary = query(() => api.transactions.summary(filter));

    expect(summary.pathname).toBe("/api/v1/transactions/summary");
    expect(summary.search).toBe(listed.search);
    for (const key of ["exclude_excluded_categories", "kpi_scope", "merged_only"]) {
      expect(summary.searchParams.get(key)).toBe("true");
    }
    expect(summary.searchParams.get("import_run_ids")).toBe("run_a,run_b");
  });

  it("adds only `sides` when it asks for both sides", () => {
    const listed = query(() => api.transactions.list(filter));
    const summary = query(() => api.transactions.summary(filter, true));

    expect(summary.searchParams.get("sides")).toBe("true");
    summary.searchParams.delete("sides");
    expect(summary.search).toBe(listed.search);
  });
});
