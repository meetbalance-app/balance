/**
 * A failed refresh keeps what is shown (#2087, the owner's decision of 6 October 2026).
 *
 * A card that already showed figures drew "This card could not be updated" over them when a refresh
 * failed, and the reader had to press "Show the last figures" to get them back. Now the figures
 * stay with a line saying when they were last brought up to date (`CardStale`), and the error state
 * is for a card with nothing to show yet. The two paths, then every card that takes the rule, read
 * from its source, so a card added or edited later cannot leave the line out unseen. Drawn in both
 * states: `currency-exposure-card.test.tsx` and `accounts-panel-keeps-what-it-shows.test.tsx`.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join, relative } from "node:path";

import { describe, expect, it } from "vitest";

import { useStaleFallback } from "./use-stale-fallback";

describe("useStaleFallback", () => {
  it("keeps the figures, marked as the last good ones, when a refresh fails", () => {
    expect(useStaleFallback(true, true)).toEqual({ errored: false, showStale: true });
  });

  it("draws the error state when a read fails with nothing to show", () => {
    expect(useStaleFallback(true, false)).toEqual({ errored: true, showStale: false });
  });

  it("draws neither once the read answers", () => {
    expect(useStaleFallback(false, true)).toEqual({ errored: false, showStale: false });
    expect(useStaleFallback(false, false)).toEqual({ errored: false, showStale: false });
  });
});

const SRC = join(__dirname, "..");

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.tsx$/.test(entry.name) && !/\.test\.tsx$/.test(entry.name) ? [path] : [];
  });
}

const CALLERS = sources(join(SRC, "components"))
  .filter((path) => readFileSync(path, "utf8").includes("useStaleFallback("))
  .map((path) => relative(SRC, path));

describe("every card that takes the rule", () => {
  it("is the fourteen dashboard cards and the accounts panel", () => {
    expect(CALLERS.sort()).toEqual(
      [
        "accounts-panel",
        "budget-overview",
        "cashflow-waterfall",
        "category-trend-card",
        "currency-exposure-card",
        "forecast-card",
        "income-expense-trend",
        "income-sources",
        "investments-widget",
        "kpi-hero",
        "net-worth-trend",
        "safe-to-spend-card",
        "savings-goals-card",
        "spend-pulse",
        "subscriptions-card",
      ].map((name) => join("components", "dashboard", `${name}.tsx`)),
    );
  });

  it.each(CALLERS)("%s draws the line over the figures it keeps", (path) => {
    const source = readFileSync(join(SRC, path), "utf8");
    expect(source).toMatch(/showStale/);
    expect(source).toMatch(/<CardStale\b/);
    // The door that handed the figures back is gone with the need for it.
    expect(source).not.toMatch(/onShowStale/);
  });
});
