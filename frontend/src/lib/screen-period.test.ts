import { renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { formatMonthLabel } from "@/lib/utils";

import { trendWindow, usePublishScreenPeriod, useScreenPeriod } from "./screen-period";

/**
 * ONE ACCOUNT'S BALANCE LINE FOLLOWS THE APP'S PERIOD (#1078, F6). Her answer of 20 September
 * 2026: the app's own period picker, no choice of its own on the card, and the fixed ninety days
 * go. The balance-trend route counts back from today, so this is where a period becomes a request
 * and a filter.
 */

const TODAY = "2026-09-25";

describe("the window one account's line draws", () => {
  it("asks for a month that ended from its first day to today, and keeps only its own days", () => {
    expect(
      trendWindow({ from_date: "2026-08-01", to_date: "2026-08-31", label: "August 2026" }, TODAY),
    ).toEqual({ days: 55, from: "2026-08-01", to: "2026-08-31", label: "August 2026" });
  });

  it("takes this month so far on a screen with no picker, not ninety days", () => {
    expect(trendWindow(null, TODAY)).toEqual({
      days: 24,
      from: "2026-09-01",
      to: TODAY,
      label: formatMonthLabel("2026-09"),
    });
  });

  it("asks for the route's two years when the screen shows everything, and stops there", () => {
    expect(trendWindow({ label: "All time" }, TODAY)).toEqual({
      days: 730,
      from: null,
      to: TODAY,
      label: "All time",
    });
    const years = trendWindow({ from_date: "2020-01-01", to_date: TODAY, label: "Range" }, TODAY);
    expect(years.days).toBe(730);
  });

  it("never asks for fewer than the two days a line needs", () => {
    expect(trendWindow({ from_date: TODAY, to_date: TODAY, label: "Today" }, TODAY).days).toBe(2);
  });
});

describe("the period a screen publishes", () => {
  it("reaches a reader elsewhere in the tree, and goes when the screen goes", () => {
    const reader = renderHook(() => useScreenPeriod());
    expect(reader.result.current).toBeNull();
    const board = renderHook(() =>
      usePublishScreenPeriod({ from_date: "2026-08-01", to_date: "2026-08-31", label: "August" }),
    );
    expect(reader.result.current).toEqual({
      from_date: "2026-08-01",
      to_date: "2026-08-31",
      label: "August",
    });
    board.unmount();
    expect(reader.result.current).toBeNull();
  });
});
