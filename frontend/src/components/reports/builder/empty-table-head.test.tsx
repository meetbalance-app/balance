/**
 * An empty table keeps its column heads (her `ANTWOORD-leeg-blok-selectie-ongedaan.md` §1), and
 * the heads come from the question rather than from rows it does not have.
 */
import { describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateWidget } from "@/lib/types";

import { EmptyTableHead, questionColumns } from "./empty-table-head";

const TABLE: ReportTemplateWidget = {
  id: "w1",
  type: "table",
  datasource: {
    key: "top_categories_by_spend",
    dimensions: ["category"],
    metrics: ["expense", "transaction_count"],
    filters: {},
  },
  style: { title: "Overspending categories" },
};

describe("questionColumns", () => {
  it("lists the dimensions first, then the metrics, and marks only the metrics numeric", () => {
    expect(questionColumns(TABLE)).toEqual([
      { key: "category", numeric: false },
      { key: "expense", numeric: true },
      { key: "transaction_count", numeric: true },
    ]);
  });

  it("names a key once when it was asked for as both a dimension and a metric", () => {
    const widget = {
      ...TABLE,
      datasource: { ...TABLE.datasource!, dimensions: ["month"], metrics: ["month", "expense"] },
    };
    expect(questionColumns(widget).map((column) => column.key)).toEqual(["month", "expense"]);
  });

  it("answers nothing for a block with no datasource", () => {
    expect(questionColumns({ id: "n1", type: "note" })).toEqual([]);
  });
});

describe("EmptyTableHead", () => {
  it("draws one head per asked column, through the caller's label, nothing under it", () => {
    const { container, unmount } = renderWithI18n(
      <EmptyTableHead widget={TABLE} label={(key) => key.toUpperCase()}>
        <p data-under-the-heads="">{"nothing here"}</p>
      </EmptyTableHead>,
    );
    const heads = [...container.querySelectorAll("thead th")];
    expect(heads.map((th) => th.textContent)).toEqual(["CATEGORY", "EXPENSE", "TRANSACTION_COUNT"]);
    expect(heads.map((th) => th.getAttribute("data-numeric"))).toEqual(["false", "true", "true"]);
    expect(container.querySelector("tbody")).toBeNull();
    const under = container.querySelector("[data-under-the-heads]");
    expect(under, "the caller's notice must be drawn").not.toBeNull();
    // Under the table, not inside it — and inside the one wrapper the print stylesheet knows.
    expect(under!.closest("table")).toBeNull();
    expect(container.querySelector("[data-empty-table]")!.contains(under!)).toBe(true);
    unmount();
  });
});
