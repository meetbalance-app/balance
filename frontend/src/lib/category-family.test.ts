import { describe, expect, it } from "vitest";

import { categoryFamily, categoryMarkColor, categoryStemColor } from "./category-family";

/**
 * Her rule of 14 September 2026 in three sentences: one colour per family, a child takes its
 * parent's, and what is not a category takes none. Each is pinned against the case that would
 * break it silently — a parent that outranks the table, a head the table does not know.
 */
describe("a category's family", () => {
  it("is its own for a seeded head, and the head's for a seeded child", () => {
    expect(categoryFamily({ id: "cat_wonen", parent_id: null })).toBe("wonen");
    expect(categoryFamily({ id: "cat_housing", parent_id: "cat_wonen" })).toBe("wonen");
    expect(categoryFamily({ id: "cat_salary", parent_id: "cat_income" })).toBe("inkomen");
  });

  it("follows the parent over the table — the tree wins", () => {
    // Seeded under Vaste lasten on a fresh install, under Entertainment on the demo.
    expect(categoryFamily({ id: "cat_subscriptions", parent_id: "cat_entertainment" })).toBe(
      "vrij",
    );
    expect(categoryFamily({ id: "cat_subscriptions", parent_id: "cat_fixed_costs" })).toBe("vast");
  });

  it("reaches a user-made category only through a seeded head", () => {
    expect(categoryFamily({ id: "cat_3fa9c0e1", parent_id: "cat_transport" })).toBe("vervoer");
    expect(categoryFamily({ id: "cat_3fa9c0e1", parent_id: null })).toBeNull();
    // A seeded child moved under a user-made head follows that head: no family.
    expect(categoryFamily({ id: "cat_salary", parent_id: "cat_3fa9c0e1" })).toBeNull();
  });

  it("is none for the buckets that are not a category, and for Geldopname", () => {
    expect(categoryFamily({ id: "cat_uncategorized" })).toBeNull();
    expect(categoryFamily({ id: "cat_internal" })).toBeNull();
    expect(categoryFamily({ id: "cat_cash" })).toBeNull();
    expect(categoryFamily(undefined)).toBeNull();
  });
});

describe("the mark beside the name", () => {
  it("is the family's token, as CSS that follows the theme", () => {
    expect(categoryMarkColor({ id: "cat_groceries" })).toBe("rgb(var(--cat-bood))");
    expect(categoryMarkColor({ id: "cat_rent", parent_id: "cat_fixed_costs" })).toBe(
      "rgb(var(--cat-vast))",
    );
  });

  it("gives Kinderen and Huisdieren a family of their own on an existing tint (her B4)", () => {
    expect(categoryFamily({ id: "cat_children" })).toBe("kinderen");
    expect(categoryFamily({ id: "cat_pets" })).toBe("huisdieren");
    // Kinderopvang follows its head, through the tree and through the table alike.
    expect(categoryFamily({ id: "cat_childcare", parent_id: "cat_children" })).toBe("kinderen");
    expect(categoryFamily({ id: "cat_childcare", parent_id: null })).toBe("kinderen");
    expect(categoryMarkColor({ id: "cat_children" })).toBe("rgb(var(--cat-vrij))");
    expect(categoryMarkColor({ id: "cat_childcare", parent_id: "cat_children" })).toBe(
      "rgb(var(--cat-vrij))",
    );
    expect(categoryMarkColor({ id: "cat_pets" })).toBe("rgb(var(--cat-eten))");
    // Geldopname stays without a family, by her ruling of 19 September.
    expect(categoryMarkColor({ id: "cat_cash" })).toBe("rgb(var(--c-neutral))");
  });

  it("keeps her two standing tokens: transfer for a transfer, neutral for no family", () => {
    expect(categoryMarkColor({ id: "cat_internal" })).toBe("rgb(var(--c-transfer))");
    expect(categoryMarkColor({ id: "cat_uncategorized" })).toBe("rgb(var(--c-neutral))");
    expect(categoryMarkColor({ id: "cat_3fa9c0e1", parent_id: null })).toBe(
      "rgb(var(--c-neutral))",
    );
    expect(categoryMarkColor(null)).toBe("rgb(var(--c-neutral))");
  });

  it("mixes the stem from the mark, 65% token to 35% surface", () => {
    expect(categoryStemColor("rgb(var(--cat-eten))")).toBe(
      "color-mix(in srgb, rgb(var(--cat-eten)) 65%, rgb(var(--c-bg-surface)))",
    );
  });
});
