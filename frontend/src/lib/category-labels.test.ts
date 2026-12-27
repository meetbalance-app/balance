import { describe, expect, it } from "vitest";

import { chosenByFamily } from "./category-labels";

/**
 * Her answer C7 of 25 September 2026: the multi-select's button counts per family ("Wonen +2" is
 * two families more), and the labels under the transaction list merge per family. A whole family
 * is one; anything less is not.
 */
const cat = (id: string, parent_id: string | null = null, is_archived = false) => ({
  id,
  parent_id,
  is_archived,
});

const TREE = [
  cat("wonen"),
  cat("huur", "wonen"),
  cat("energie", "wonen"),
  cat("oud", "wonen", true),
  cat("vrij"),
  cat("sport", "vrij"),
];

const units = (chosen: string[]) =>
  chosenByFamily(chosen, TREE).map((unit) => [unit.head.id, unit.ids]);

describe("chosenByFamily", () => {
  it("makes a whole family one entry, headed by its parent and carrying every id", () => {
    expect(units(["wonen", "huur", "energie", "sport"])).toEqual([
      ["wonen", ["wonen", "huur", "energie"]],
      ["sport", ["sport"]],
    ]);
  });

  it("counts a family that is only partly chosen category by category", () => {
    expect(units(["wonen", "huur"])).toEqual([
      ["wonen", ["wonen"]],
      ["huur", ["huur"]],
    ]);
    expect(units(["huur", "energie"])).toEqual([
      ["huur", ["huur"]],
      ["energie", ["energie"]],
    ]);
  });

  it("does not wait for an archived child, and a family stands where its parent was chosen", () => {
    expect(units(["sport", "energie", "huur", "wonen", "vrij"])).toEqual([
      ["wonen", ["wonen", "huur", "energie"]],
      ["vrij", ["vrij", "sport"]],
    ]);
  });

  it("drops an id the list does not hold", () => {
    expect(units(["gone", "vrij"])).toEqual([["vrij", ["vrij"]]]);
  });
});
