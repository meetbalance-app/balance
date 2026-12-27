/**
 * The cover names the accounts covered, or says nothing (#658).
 *
 * A line naming the accounts is a claim about every figure under it. Before the scope existed there
 * were two ways to fill it — invent it, or derive a list per widget — and the issue chose silence
 * over both. Silence is no longer the only honest option: every resolved widget carries the scope it
 * was answered under, so the cover can READ it.
 *
 * Each of the four refusals below is a separate way the sentence could stop being true, and each is
 * asserted separately. A single test of the happy path would pass on a rule that says the line
 * whenever ANY widget has a scope, which is the version that would put a false claim on a cover.
 */
import { describe, expect, it } from "vitest";

import type { ReportResolvedWidget, ReportWidgetScope } from "@/lib/types";

import { coveredAccounts } from "./cover-scope";

const CASHFLOW: ReportWidgetScope = {
  name: "cashflow",
  excludes_internal_transfers: true,
  excludes_duplicates: true,
  excludes_own_counterparties: true,
  excludes_cashflow_excluded_categories: true,
  restricts_accounts: true,
  account_ids: ["acc_1", "acc_2"],
  account_names: ["Betaalrekening", "Spaarrekening"],
};

function widget(scope: ReportWidgetScope | null | undefined, id = "w1"): ReportResolvedWidget {
  return {
    widget_id: id,
    widget_type: "table",
    datasource_key: "transactions_by_category",
    dataset: [],
    question:
      scope === undefined
        ? undefined
        : {
            datasource_key: "transactions_by_category",
            dimensions: [],
            metrics: [],
            filters: {},
            from_date: "2026-01-01",
            to_date: "2026-01-31",
            scope,
          },
  } as unknown as ReportResolvedWidget;
}

describe("it names the accounts when the whole report agrees", () => {
  it("prints them when every block carries the same scope", () => {
    expect(coveredAccounts([widget(CASHFLOW, "w1"), widget(CASHFLOW, "w2")])).toEqual([
      "Betaalrekening",
      "Spaarrekening",
    ]);
  });

  it("names every account a block may draw from, whatever the blocks' order (#2172)", () => {
    /* A month table leaves out an account closed before its month; a twelve-month sparkline beside
       it still reads that account's rows. Same accounts, so one scope, and the cover names both. */
    const monthTable = { ...CASHFLOW, account_names: ["Betaalrekening"] };
    const both = ["Betaalrekening", "Spaarrekening"];
    expect(coveredAccounts([widget(monthTable), widget(CASHFLOW, "w2")])).toEqual(both);
    expect(coveredAccounts([widget(CASHFLOW), widget(monthTable, "w2")])).toEqual(both);
  });
});

describe("and says nothing in every other case", () => {
  it("is silent when two blocks carry different scopes", () => {
    const spend = { ...CASHFLOW, name: "spend" };
    expect(coveredAccounts([widget(CASHFLOW), widget(spend, "w2")])).toBeNull();
  });

  it("is silent when two blocks name the same scope over different accounts", () => {
    const other = { ...CASHFLOW, account_ids: ["acc_1"], account_names: ["Betaalrekening"] };
    expect(coveredAccounts([widget(CASHFLOW), widget(other, "w2")])).toBeNull();
  });

  it("is silent when one block reads no transactions at all", () => {
    /* `net_worth_history` and its two siblings carry a null scope. That is NOT neutral: an accounts
       line is not true of them, so a report holding one has no single answer. */
    expect(coveredAccounts([widget(CASHFLOW), widget(null, "w2")])).toBeNull();
  });

  it("is silent when one block predates the stamp", () => {
    // An archived run rendered before the scope existed says nothing, so the report says nothing.
    expect(coveredAccounts([widget(CASHFLOW), widget(undefined, "w2")])).toBeNull();
  });

  it("is silent when the scope restricts no accounts", () => {
    /* "Every account" is a claim this payload cannot support: `account_names` lists the accounts a
       figure MAY draw from, never the ones that exist. */
    const unrestricted = { ...CASHFLOW, restricts_accounts: false };
    expect(coveredAccounts([widget(unrestricted)])).toBeNull();
  });

  it("is silent when the restriction names no accounts", () => {
    const empty = { ...CASHFLOW, account_names: [] };
    expect(coveredAccounts([widget(empty)])).toBeNull();
  });

  it("is silent for a report with no resolved blocks", () => {
    expect(coveredAccounts([])).toBeNull();
  });
});
