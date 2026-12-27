/**
 * A statement from the palette is born with a source the statement renderer can draw.
 *
 * MEASURED 13 September 2026 on the review instance, on a ledger with eighteen months of rows: the
 * palette's `Overzicht` landed on the sheet as two column heads and nothing under them. Its
 * default datasource was the income-versus-expense TREND — month rows with `income`, `expense`,
 * `net` — while the renderer's statement branch reads `kind`, `group`, `amount`, `previous` and
 * `delta_pct` off its rows and, with `Regels` on `Hoofdregels`, keeps only the rows whose `kind`
 * is `total`. A month row has no kind; every row was dropped; the block was empty on every ledger
 * there is. The shipped templates never had the problem because they name the statement's own
 * source (`profit_loss`, one `line` per row, with the comparison the column needs).
 */
import { describe, expect, it } from "vitest";

import { __testing } from "./report-builder-studio";

describe("a new statement block", () => {
  it("asks a statement source, one line per row, with the comparison its column needs", () => {
    const source = __testing.defaultDatasourceFor("statement");
    expect(["profit_loss", "cashflow_statement"], "a source the statement branch draws").toContain(
      source.key,
    );
    expect(source.dimensions).toEqual(["line"]);
    expect(source.metrics).toEqual(expect.arrayContaining(["amount", "previous", "delta_pct"]));
    expect(source.filters.compare_to).toBe("previous_period");
    expect(source.filters.exclude_internal).toBe(true);
  });
});
