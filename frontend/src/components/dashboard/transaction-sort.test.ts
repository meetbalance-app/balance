/**
 * The order the category column sorts in (#1077, F45).
 *
 * The owner's decision of 25 September 2026: on the text as shown. The shown text is the reader's
 * — the category's name in the screen's language, "Internal transfer" on a transfer, a dash on a
 * row with no category — so the client sends the order and the server sorts the whole filter by it.
 */
import { describe, expect, it } from "vitest";

import type { CategoryRead } from "@/lib/types";

import { categorySortOrder } from "./transaction-sort";

const category = (id: string, name: string) => ({ id, name }) as CategoryRead;

describe("categorySortOrder", () => {
  it("orders every category by the label it is shown under, not by its id", () => {
    const order = categorySortOrder(
      [category("cat_a", "Zorg"), category("cat_z", "Auto"), category("cat_m", "Kleding")],
      (c) => c.name,
      "Interne overboeking",
      "nl",
    );
    expect(order.filter((id) => id.startsWith("cat_") && id !== "cat_internal")).toEqual([
      "cat_z",
      "cat_m",
      "cat_a",
    ]);
  });

  it("places a transfer where its own label falls, whatever its category is called", () => {
    const order = categorySortOrder(
      [category("cat_internal", "Kruispost"), category("cat_b", "Boodschappen")],
      (c) => c.name,
      "Internal transfer",
      "en",
    );
    expect(order).toEqual(["-", "cat_b", "cat_internal"]);
  });

  it("reads the label through the resolver it is handed, accents and case set aside", () => {
    const names: Record<string, string> = { cat_e: "Éten", cat_d: "drinken" };
    const order = categorySortOrder(
      [category("cat_e", "x"), category("cat_d", "y")],
      (c) => names[c.id] ?? c.name,
      "Internal transfer",
      "nl",
    );
    expect(order.indexOf("cat_d")).toBeLessThan(order.indexOf("cat_e"));
  });
});
