import { describe, expect, it } from "vitest";

import { datasourceLabel } from "./widget-labels";

const t = (key: string) =>
  key === "reports.builderUi.datasource.top_categories_by_spend.label"
    ? "Top categorieën op uitgaven"
    : key;

describe("a datasource's name on paper", () => {
  it("is the dictionary's label, in the reader's language", () => {
    expect(datasourceLabel("top_categories_by_spend", t)).toBe("Top categorieën op uitgaven");
  });

  it("is humanised, never raw, for a key the dictionary has no label for", () => {
    expect(datasourceLabel("age_of_money", t)).toBe("Age Of Money");
  });

  it("is a hyphen for a block with no datasource at all", () => {
    expect(datasourceLabel(undefined, t)).toBe("-");
  });
});
