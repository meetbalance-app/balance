/**
 * The shelf tile's bars take the colour of their group, not of their place in the row (#1682).
 *
 * `MiniBars` coloured by `index % 2`, so on a shelf with one income and one expense beside it the
 * expense stood in the income colour, and two expenses side by side came out one of each.
 */
import { describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";

import { TemplatePortrait } from "./template-portrait";

function bars(sourceKey: string, metrics: string[], dataset: Array<Record<string, unknown>>) {
  const widget = {
    id: "w1",
    type: "bar",
    datasource: { key: sourceKey, dimensions: ["line"], metrics },
  } as unknown as ReportTemplateWidget;
  const resolved = { widget_id: "w1", dataset } as unknown as ReportResolvedWidget;
  const { container } = renderWithI18n(<TemplatePortrait widget={widget} resolved={resolved} />);
  return Array.from(container.querySelectorAll("span.rounded-t-\\[2px\\]")).map((bar) =>
    bar.classList.contains("bg-expense")
      ? "expense"
      : bar.classList.contains("bg-income")
        ? "income"
        : "?",
  );
}

describe("the colour of a shelf tile's bar", () => {
  it("is the expense colour for two expenses side by side", () => {
    expect(
      bars(
        "profit_loss",
        ["amount"],
        [
          { group: "expense", label: "Rent", amount: 900 },
          { group: "expense", label: "Groceries", amount: 120 },
        ],
      ),
    ).toEqual(["expense", "expense"]);
  });

  it("follows the group whatever the order", () => {
    expect(
      bars(
        "profit_loss",
        ["amount"],
        [
          { group: "expense", label: "Rent", amount: 900 },
          { group: "income", label: "Salary", amount: 3000 },
        ],
      ),
    ).toEqual(["expense", "income"]);
  });

  it("reads a signed amount as its direction when the row names no group", () => {
    expect(
      bars(
        "cashflow_statement",
        ["amount"],
        [
          { label: "Out", amount: -40, signed: true },
          { label: "In", amount: 75, signed: true },
        ],
      ),
    ).toEqual(["expense", "income"]);
  });

  it("reads an expense metric as money going out", () => {
    expect(
      bars("top_categories_by_spend", ["expense"], [{ expense: 50 }, { expense: 30 }]),
    ).toEqual(["expense", "expense"]);
  });
});
