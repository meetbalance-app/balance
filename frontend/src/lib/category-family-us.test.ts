/**
 * THE TEN AMERICAN CATEGORIES TAKE THEIR FAMILY'S COLOUR (#1884), her table of 1 October 2026: no
 * new colour, a child inherits its family's, and a transfer takes `--c-transfer`. Asked through the
 * tree (the id with its parent, as the screens hand it) and through the table alone (an id with no
 * parent given), because a mark is drawn both ways; neither may fall to the neutral.
 */
import { describe, expect, it } from "vitest";
import { categoryMarkColor } from "./category-family";

const TABLE: [id: string, parent: string, token: string][] = [
  ["cat_transfers", "", "--c-transfer"],
  ["cat_card_payment", "cat_transfers", "--c-transfer"],
  ["cat_card_fees", "cat_fixed_costs", "--cat-vast"],
  ["cat_car_payment", "cat_fixed_costs", "--cat-vast"],
  ["cat_student_loan", "cat_fixed_costs", "--cat-vast"],
  ["cat_sales_tax", "cat_fixed_costs", "--cat-vast"],
  ["cat_property_tax", "cat_wonen", "--cat-wonen"],
  ["cat_tips", "cat_dining", "--cat-eten"],
  ["cat_retirement", "cat_savings", "--cat-sparen"],
  ["cat_hsa", "cat_savings", "--cat-sparen"],
];

describe("the American categories' marks", () => {
  it.each(TABLE)("%s draws %s's family token through the tree", (id, parent, token) => {
    expect(categoryMarkColor({ id, parent_id: parent || null })).toBe(`rgb(var(${token}))`);
  });

  it.each(TABLE)("%s draws the same token from the table alone", (id, _parent, token) => {
    expect(categoryMarkColor({ id })).toBe(`rgb(var(${token}))`);
  });
});
