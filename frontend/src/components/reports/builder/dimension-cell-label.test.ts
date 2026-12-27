import { describe, expect, it } from "vitest";

import { cellKey, dimensionCellLabel, namedCells, workbookNameWords } from "./dimension-cell-label";

/* A dictionary of five words: the curated groceries category and four of the planner's names. */
const WORDS: Record<string, string> = {
  "categoryNames.cat_groceries": "Boodschappen",
  "reports.builderUi.serverLabel.drawdown": "Onttrekking",
  "reports.builderUi.serverLabel.income": "Inkomsten",
  "reports.builderUi.serverLabel.savings": "Sparen",
  "reports.builderUi.serverLabel.total_income": "Totale inkomsten",
};
const t = (key: string) => WORDS[key] ?? key;

describe("a dimension cell's spelling", () => {
  it("names a category by its id when the row carries one (#912)", () => {
    const row = { category: "Groceries", category_id: "cat_groceries", expense: 120 };
    expect(dimensionCellLabel(row, "category", t)).toBe("Boodschappen");
  });

  it("keeps the stored name when the row carries no id — a name is never guessed", () => {
    expect(dimensionCellLabel({ category: "Groceries", expense: 120 }, "category", t)).toBe(
      "Groceries",
    );
  });

  it("keeps the stored name for an id the dictionary does not know (the reader's own)", () => {
    const row = { category: "Vioolles", category_id: "cat_9f2a", expense: 40 };
    expect(dimensionCellLabel(row, "category", t)).toBe("Vioolles");
  });

  it("names a node or a line the planner made up by that name (#1683)", () => {
    expect(dimensionCellLabel({ source: "Drawdown", target: "Income" }, "source", t)).toBe(
      "Onttrekking",
    );
    // The planner pads a name that meets a category's with spaces; the key is the same.
    expect(dimensionCellLabel({ target: "Drawdown " }, "target", t)).toBe("Onttrekking");
    expect(dimensionCellLabel({ label: "Drawdown" }, "label", t)).toBe("Onttrekking");
  });

  it("reads a planner's name by the same key whatever separators stand at either end", () => {
    expect(dimensionCellLabel({ label: "Total income" }, "label", t)).toBe("Totale inkomsten");
    expect(dimensionCellLabel({ label: "-- Total income! " }, "label", t)).toBe("Totale inkomsten");
    expect(dimensionCellLabel({ label: "__Total  income__" }, "label", t)).toBe("Totale inkomsten");
    // A name of separators only makes no key, and stands as it came.
    expect(dimensionCellLabel({ label: " -- " }, "label", t)).toBe(" -- ");
  });

  it("keeps a name the dictionary does not hold, and never reads a category by its name", () => {
    expect(dimensionCellLabel({ target: "Vioolles" }, "target", t)).toBe("Vioolles");
    expect(dimensionCellLabel({ source: undefined }, "source", t)).toBe("-");
    expect(
      dimensionCellLabel({ category: "Drawdown", category_id: "cat_9f2a" }, "category", t),
    ).toBe("Drawdown");
  });

  it("leaves any other value as it came, and a missing label keeps its hyphen", () => {
    // The period spelling itself is `block-span.test.ts`'s; this only hands the cell over.
    expect(dimensionCellLabel({ merchant: "Albert Heijn" }, "merchant", t)).toBe("Albert Heijn");
    expect(dimensionCellLabel({}, "merchant", t)).toBe("-");
  });

  it("names a flow's category end by the id it carries beside it (#1782)", () => {
    const row = { source: "Income", target: "Groceries", target_category_id: "cat_groceries" };
    expect(dimensionCellLabel(row, "target", t)).toBe("Boodschappen");
    // The other end is the planner's hub, named by its name as before.
    expect(dimensionCellLabel(row, "source", t)).toBe("Inkomsten");
  });

  it("never reads a flow's category end by the planner's names, even when they spell alike", () => {
    // The reader's own category called "Savings" is not the planner's Savings node.
    const row = { source: "Income", target: "Savings", target_category_id: "c_7b1e" };
    expect(dimensionCellLabel(row, "target", t)).toBe("Savings");
    expect(dimensionCellLabel({ source: "Income", target: "Savings" }, "target", t)).toBe("Sparen");
  });
});

describe("the names a block's rows give one column (#1782)", () => {
  const FLOW = [
    { source: "Salary", target: "Income", source_category_id: "c_salary" },
    { source: "Income", target: "Groceries", target_category_id: "cat_groceries" },
    { source: "Drawdown ", target: "Income" },
  ];

  it("maps each stored name, trimmed as the flow trims it, to the name the cell prints", () => {
    expect([...namedCells(FLOW, "source", t)]).toEqual([
      ["Salary", "Salary"],
      ["Income", "Inkomsten"],
      ["Drawdown", "Onttrekking"],
    ]);
    expect(namedCells(FLOW, "target", t).get("Groceries")).toBe("Boodschappen");
    const table = [{ category: "Groceries", category_id: "cat_groceries", expense: 1 }];
    expect(namedCells(table, "category", t).get("Groceries")).toBe("Boodschappen");
  });

  it("maps nothing for a column that holds no name — a period is spelled by each surface", () => {
    expect(namedCells([{ month: "2026-08", net: 1 }], "month", t).size).toBe(0);
    expect(namedCells([{ merchant: "Albert Heijn" }], "merchant", t).size).toBe(0);
    expect(namedCells([{ source: null }], "source", t).size).toBe(0);
  });
});

describe("what a cell is, and the workbook's words for it (#1782)", () => {
  it("is a category's id at its column where the row carries one, and the name, trimmed, where it does not", () => {
    const loop = { source: "Income", target: "Income ", source_category_id: "c_named_income" };
    expect(cellKey(loop, "source")).toBe("#source:c_named_income");
    expect(cellKey(loop, "target")).toBe("Income");
    expect(cellKey({ label: "Groceries", label_category_id: "cat_groceries" }, "label")).toBe(
      "#label:cat_groceries",
    );
    // One category on both sides of the hub is two nodes (#1686), never one node in two columns.
    const both = { source: "Income", target: "Groceries", target_category_id: "cat_groceries" };
    const back = { source: "Groceries", target: "Income", source_category_id: "cat_groceries" };
    expect(cellKey(both, "target")).not.toBe(cellKey(back, "source"));
    expect(cellKey({ month: "2026-08" }, "month")).toBe("2026-08");
  });

  it("names a category by its id and a planner's name by its column, only where they differ", () => {
    expect(
      workbookNameWords(
        [
          { label: "Groceries", label_category_id: "cat_groceries", amount: 1 },
          { source: "Income", target: "Income", source_category_id: "c_named_income" },
          { source: "Drawdown ", target: "Income" },
          { month: "2026-08", net: 1 },
        ],
        t,
      ),
    ).toEqual([
      ["category.cat_groceries", "Boodschappen"],
      ["cell.target.Income", "Inkomsten"],
      ["cell.source.Drawdown", "Onttrekking"],
      ["cell.target.Income", "Inkomsten"],
    ]);
  });
});
