import { describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n, screen } from "@/test/render";
import type { ReportTemplateWidget } from "@/lib/types";

import { YearsTableInspector, yearsTableLensOf } from "./years-table-inspector";

/**
 * The years table's inspector (#1668): its one question is the lens, one of the Insights page's
 * three, stored on the datasource's filters where the planner reads it.
 */

const block = (filters: Record<string, unknown> = {}): ReportTemplateWidget => ({
  id: "w_years",
  type: "years_table",
  datasource: { key: "insights_years", dimensions: [], metrics: [], filters },
});

describe("YearsTableInspector", () => {
  it("reads a block saved without a lens as per year", () => {
    expect(yearsTableLensOf(block())).toBe("year");
    expect(yearsTableLensOf(block({ lens: "income" }))).toBe("income");
    expect(yearsTableLensOf(block({ lens: "quarter" }))).toBe("year");
  });

  it("stores the lens it is given on the datasource's filters, and keeps the rest", () => {
    const onChange = vi.fn();
    renderWithI18n(<YearsTableInspector widget={block({ lens: "year" })} onChange={onChange} />);
    expect(screen.getByRole("button", { name: "Per year" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    fireEvent.click(screen.getByRole("button", { name: "Per month" }));
    const next = onChange.mock.calls[0]![0] as ReportTemplateWidget;
    expect(next.datasource).toEqual({
      key: "insights_years",
      dimensions: [],
      metrics: [],
      filters: { lens: "month" },
    });
  });

  it("says what the block reads", () => {
    renderWithI18n(<YearsTableInspector widget={block()} onChange={vi.fn()} />);
    expect(screen.getByText(/^The table from Insights, from the same figures/)).toBeInTheDocument();
  });
});
