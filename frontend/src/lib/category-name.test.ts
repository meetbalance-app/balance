import { describe, expect, it } from "vitest";

import { LOOKS_LIKE_AN_ID, displayCategoryName } from "./category-name";

/**
 * THE RULE IS NARROW ON PURPOSE, and both halves of that are worth pinning: a schema key must not
 * reach a reader, and a category a reader named themselves must not be mistaken for one.
 */
describe("a name still shaped like a key", () => {
  const t = (key: string) => (key === "common.unknown" ? "Onbekend" : key);

  it("becomes the ordinary unknown", () => {
    expect(displayCategoryName("cat_shopping", t)).toBe("Onbekend");
    expect(displayCategoryName("cat_income_other", t)).toBe("Onbekend");
  });

  it("leaves a real name alone, including one with an underscore in it", () => {
    expect(displayCategoryName("Boodschappen", t)).toBe("Boodschappen");
    expect(displayCategoryName("Eten_en_drinken", t)).toBe("Eten_en_drinken");
    // A reader's own category that happens to start with "cat" is not a key.
    expect(displayCategoryName("Catering", t)).toBe("Catering");
    expect(displayCategoryName("cat food", t)).toBe("cat food");
  });

  it("matches only the shape this app generates", () => {
    expect(LOOKS_LIKE_AN_ID.test("cat_groceries")).toBe(true);
    expect(LOOKS_LIKE_AN_ID.test("acc_main")).toBe(false);
    expect(LOOKS_LIKE_AN_ID.test("cat_Groceries")).toBe(false);
    expect(LOOKS_LIKE_AN_ID.test("")).toBe(false);
  });
});
