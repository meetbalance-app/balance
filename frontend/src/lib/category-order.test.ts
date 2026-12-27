import { describe, expect, it } from "vitest";

import type { CategoryRead } from "@/lib/types";

import { byReaderOrder, flatOrder, moveTo } from "./category-order";

/**
 * THE ORDER THE CATEGORIES PANEL DRAWS AND SENDS (#1078, F54). The comparator has to agree with the
 * board's `(sort_order, name)` with nulls last, and a move has to send the whole list, heads with
 * their children first, because the route writes position in it.
 */

const cat = (id: string, name: string, sort_order: number | null = null): CategoryRead => ({
  id,
  name,
  color: null,
  icon: null,
  base_currency: "EUR",
  monthly_budget: 0,
  is_system: false,
  sort_order,
});

describe("the reader's order", () => {
  it("puts what was placed first, in its places, and what nobody placed after it by name", () => {
    const sorted = [
      cat("rent", "Rent"),
      cat("fuel", "Fuel", 1),
      cat("food", "Groceries"),
      cat("home", "Housing", 0),
    ].sort(byReaderOrder);
    expect(sorted.map((c) => c.id)).toEqual(["home", "fuel", "food", "rent"]);
  });

  it("reads a list nobody reordered in the order the API sends it", () => {
    const sorted = [cat("c", "Groceries"), cat("a", "Clothing"), cat("b", "Fuel")].sort(
      byReaderOrder,
    );
    expect(sorted.map((c) => c.name)).toEqual(["Clothing", "Fuel", "Groceries"]);
  });
});

describe("a move", () => {
  it("puts one id where another stands, in either direction", () => {
    expect(moveTo(["a", "b", "c", "d"], "a", "c")).toEqual(["b", "c", "a", "d"]);
    expect(moveTo(["a", "b", "c", "d"], "d", "b")).toEqual(["a", "d", "b", "c"]);
  });

  it("says so when nothing would move", () => {
    expect(moveTo(["a", "b"], "a", "a")).toBeNull();
    expect(moveTo(["a", "b"], "a", "x")).toBeNull();
  });

  it("is sent as the whole list: every head with its own children behind it, then the rest", () => {
    const order = flatOrder({
      heads: ["home", "travel"],
      children: new Map([
        ["home", ["rent", "energy"]],
        ["travel", ["fuel"]],
      ]),
      loose: ["groceries", "cat_uncategorized"],
    });
    expect(order).toEqual([
      "home",
      "rent",
      "energy",
      "travel",
      "fuel",
      "groceries",
      "cat_uncategorized",
    ]);
  });
});
