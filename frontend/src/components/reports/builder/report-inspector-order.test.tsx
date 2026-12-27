/**
 * The inspector renders its fields in the order it declares them.
 *
 * The owner's decision of 2 September, on a finding from the round before it: `GROUPS[type].fields`
 * has always been an ORDERED list, and the panel only ever asked it "is this field in the set?"
 * (`shows`). So the declaration and the drawing were two independent orders that happened to agree
 * for most types and not for all of them, and nothing could tell you which.
 *
 * THIS IS THE ASSERTION THAT MAKES IT ONE ORDER. It reads the fields off the rendered panel and
 * compares them to the declaration, for every type the panel knows — so a field added to a
 * declaration in the wrong place, or drawn in the wrong band, fails here rather than shipping.
 *
 * IT FAILED WHEN IT WAS WRITTEN, on FOUR of the twelve: `bar`, `line`, `area` and `stacked_bar`
 * declare `series` before `groupBy` and drew `Segmentatie` above `Reeksen`. Measured by disabling
 * the sort and running this file — 4 failed, 9 passed.
 *
 * A FIFTH WAS PREDICTED AND DID NOT HAPPEN, which is why the number above is measured rather than
 * reasoned: `kpi` declares `compareTo` before `caption` and renders them the other way round, but
 * `compareTo` only appears on a datasource that carries a comparison and this fixture's does not.
 * The order between two fields, one of which is not drawn, is not an order. If a KPI fixture on
 * `profit_loss` is ever added here, that pair becomes measurable and this file will say so.
 */
import { describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateWidget, ReportWidgetType } from "@/lib/types";

import { WidgetPropertiesPanel, panelFieldsFor } from "./widget-properties-panel";

const TYPES: ReportWidgetType[] = [
  "table",
  "statement",
  "bar",
  "line",
  "area",
  "stacked_bar",
  "pie",
  "radar",
  "scatter",
  "sankey",
  "kpi",
  "custom_kpi",
];

function widgetOf(type: ReportWidgetType): ReportTemplateWidget {
  return {
    id: `w-${type}`,
    type,
    datasource: {
      key: "cashflow_by_category",
      dimensions: ["month"],
      metrics: ["amount"],
      filters: {},
    },
    style: { title: type },
  } as unknown as ReportTemplateWidget;
}

describe("the inspector's field order", () => {
  it.each(TYPES)("draws %s's fields in the order it writes them down", (type) => {
    const { container, unmount } = renderWithI18n(
      <WidgetPropertiesPanel widget={widgetOf(type)} onChange={vi.fn()} onDelete={vi.fn()} />,
    );

    const drawn = [...container.querySelectorAll("[data-panel-field]")].map(
      (node) => node.getAttribute("data-panel-field") ?? "",
    );

    /* THE DECLARATION, NARROWED TO WHAT THIS WIDGET ACTUALLY SHOWS. A field can be declared and
       still not drawn — `compareTo` needs a datasource that carries a comparison — so the
       comparison is against the declared order RESTRICTED to what was drawn. That measures the
       ORDER, which is the subject, and not which fields a fixture happens to light up. */
    const declared: string[] = panelFieldsFor(type).filter((field) => drawn.includes(field));

    expect(drawn.filter((field) => declared.includes(field))).toEqual(declared);
    unmount();
  });

  it("a table asks about its columns once", () => {
    /* THE READ LAYER (the owner's ruling: "met een leeslaag en niet met een migratie"). A table
       carried `Kolommen` for its dimensions and `Reeksen` for its metrics — two controls for one
       question, on the one shape where both print as columns. */
    const { container } = renderWithI18n(
      <WidgetPropertiesPanel widget={widgetOf("table")} onChange={vi.fn()} onDelete={vi.fn()} />,
    );
    const fields = [...container.querySelectorAll("[data-panel-field]")].map((node) =>
      node.getAttribute("data-panel-field"),
    );
    expect(fields).toContain("columns");
    expect(fields, "and not the two it replaces").not.toContain("groupBy");
    expect(fields, "and not the two it replaces").not.toContain("series");
  });
});
