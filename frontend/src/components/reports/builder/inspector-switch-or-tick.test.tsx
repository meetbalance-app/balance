/**
 * Her ruling of 12 September 2026 (§20, measurable as M6d): "een los aan/uit is een schakelaar,
 * dezelfde als Vergelijk met vorige periode in de periodekiezer, op een rij met het label links.
 * Een vinkje bestaat alleen binnen een lijst van leden."
 *
 * So the panel may carry a `role="switch"` for every loose on/off and no `input[type=checkbox]` at
 * all — the one list of members it shows (a table's columns, a chart's series) is drawn as a check
 * ROW of its own, and the report filter's lists live in another component.
 */
import { describe, expect, it, vi } from "vitest";

import type { ReportTemplateWidget } from "@/lib/types";
import en from "@/lib/i18n/messages/en.json";
import { renderWithI18n } from "@/test/render";

import { WidgetPropertiesPanel } from "./widget-properties-panel";

const B = en.reports.builderUi;

function widgetOf(type: string, key = "cashflow_by_category"): ReportTemplateWidget {
  return {
    id: "w1",
    type,
    datasource: { key, dimensions: ["month"], metrics: ["amount"], filters: {} },
    style: { title: "", text: "" },
  } as unknown as ReportTemplateWidget;
}

describe("a loose on/off is a switch", () => {
  it.each([
    ["note", "cashflow_by_category", [B.note.showHeading]],
    ["sankey", "cashflow_by_category", [B.fieldFlowValues, B.excludeInternal]],
    ["statement", "profit_loss", [B.fieldCompareColumn, B.fieldPercentOfIncome]],
    ["table", "cashflow_by_category", [B.fieldTotalRow, B.excludeInternal]],
    ["bar", "cashflow_by_category", [B.fieldBarValues]],
    ["pie", "top_categories_by_spend", [B.fieldOtherBucket]],
  ])("draws every on/off of a %s as a switch row, label left", (type, key, labels) => {
    const { container, unmount } = renderWithI18n(
      <WidgetPropertiesPanel widget={widgetOf(type, key)} onChange={vi.fn()} />,
    );
    expect(container.querySelector('input[type="checkbox"]')).toBeNull();
    const switches = Array.from(container.querySelectorAll('[role="switch"]')).map((el) =>
      (el.textContent ?? "").trim(),
    );
    for (const label of labels) {
      expect(switches, `${type}: ${label}`).toContain(label);
    }
    unmount();
  });

  it("keeps a list of members as ticks — a table's columns are several, not one", () => {
    const { container } = renderWithI18n(
      <WidgetPropertiesPanel widget={widgetOf("table")} onChange={vi.fn()} />,
    );
    /* The check row for a member list is her own drawing (§20's Kolommen), rendered by the panel
       as pressable rows with `aria-pressed` rather than browser ticks — what this asserts is that
       the members did not become switches. */
    const switches = Array.from(container.querySelectorAll('[role="switch"]')).map((el) =>
      (el.textContent ?? "").trim(),
    );
    expect(switches).not.toContain("Month");
    expect(switches).not.toContain("Amount");
  });
});
