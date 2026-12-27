/**
 * Her sparkline's inspector — §30 read as a list: "Titel · De reeks · Groeperen per (maand · week)
 * · Terugblik (6 · 12 · 24) · Periode · verwijderen. Geen waardeas, geen legenda, geen
 * vergelijking, geen kleurkeuze."
 *
 * And the one ruling that is about the CONFIG rather than the labels: the lookback lives on the
 * datasource filters, because it moves the window the planner reads and `widgetQuestion` compares
 * filters — a lookback on `style` would change the paper without costing a re-resolve.
 */
import { fireEvent, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CategoryRead, ReportTemplateWidget } from "@/lib/types";
import en from "@/lib/i18n/messages/en.json";
import { renderWithI18n } from "@/test/render";

import { sparklineSeriesOf, withSparklineSeries } from "./sparkline-inspector";
import { WidgetPropertiesPanel } from "./widget-properties-panel";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

/* The fifth series opens her C2 picker (#1388), which counts the categories when it opens — a
   request this file is not about, and one a test box has nobody to answer. */
vi.mock("@/hooks/queries/categories", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return { ...actual, useCategoryUsage: () => ({ data: undefined }) };
});

const B = en.reports.builderUi;

function sparkline(
  overrides: Partial<ReportTemplateWidget["datasource"]> = {},
): ReportTemplateWidget {
  return {
    id: "w1",
    type: "sparkline",
    datasource: {
      key: "net_worth_history",
      dimensions: ["month"],
      metrics: ["net_worth"],
      filters: { exclude_internal: true, lookback: 12 },
      ...overrides,
    },
    style: { title: "" },
  };
}

function labelsOf(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll(".panel-field-label")).map((el) =>
    (el.textContent ?? "").trim(),
  );
}

describe("the shortest inspector of the twelve", () => {
  it("asks title, the series, the grain, the lookback and the period — in that order", () => {
    const { container } = renderWithI18n(
      <WidgetPropertiesPanel widget={sparkline()} onChange={vi.fn()} onDelete={vi.fn()} />,
    );
    expect(labelsOf(container)).toEqual([
      B.fieldTitle,
      B.sparkline.series,
      B.sparkline.groupBy,
      B.sparkline.lookback,
      B.fieldPeriod,
    ]);
  });

  it("offers none of the fields her drawing lists as deliberately absent", () => {
    const { container } = renderWithI18n(
      <WidgetPropertiesPanel widget={sparkline()} onChange={vi.fn()} />,
    );
    const labels = labelsOf(container);
    for (const absent of [
      B.fieldDatasource,
      B.fieldSeries,
      B.fieldValueAxis,
      B.fieldLegend,
      B.compareTo,
    ]) {
      expect(labels).not.toContain(absent);
    }
  });

  it("carries her two help lines and the delete under the period", () => {
    const { container } = renderWithI18n(
      <WidgetPropertiesPanel widget={sparkline()} onChange={vi.fn()} onDelete={vi.fn()} />,
    );
    const text = container.textContent ?? "";
    expect(text).toContain(B.sparkline.noCategoryGrain);
    expect(text).toContain(B.sparkline.periodIsTheEnd);
    expect(text.indexOf(B.fieldPeriod)).toBeLessThan(text.indexOf(en.common.widgetDeleteAria));
  });

  it("offers exactly her three lookbacks and her two grains as chips", () => {
    renderWithI18n(<WidgetPropertiesPanel widget={sparkline()} onChange={vi.fn()} />);
    const pressed = (name: string) =>
      screen.getByRole("button", { name }).getAttribute("aria-pressed");
    expect(pressed("6")).toBe("false");
    expect(pressed("12")).toBe("true");
    expect(pressed("24")).toBe("false");
    expect(pressed(B.sparkline.grain.month)).toBe("true");
    expect(pressed(B.sparkline.grain.week)).toBe("false");
    expect(screen.queryByRole("button", { name: /categor/i })).toBeNull();
  });
});

describe("what a chip changes in the config", () => {
  it("puts the lookback on the filters, where the planner reads it", () => {
    const onChange = vi.fn();
    renderWithI18n(<WidgetPropertiesPanel widget={sparkline()} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "24" }));
    const next = onChange.mock.calls[0]![0] as ReportTemplateWidget;
    expect(next.datasource?.filters.lookback).toBe(24);
    expect(next.style?.lookback).toBeUndefined();
  });

  it("makes the week the block's one dimension", () => {
    const onChange = vi.fn();
    renderWithI18n(<WidgetPropertiesPanel widget={sparkline()} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: B.sparkline.grain.week }));
    const next = onChange.mock.calls[0]![0] as ReportTemplateWidget;
    expect(next.datasource?.dimensions).toEqual(["week"]);
    expect(next.datasource?.metrics).toEqual(["net_worth"]);
    expect(next.datasource?.filters.lookback).toBe(12);
  });
});

describe("the five series", () => {
  it("reads the series off the datasource, and one category off its filter", () => {
    expect(sparklineSeriesOf(sparkline())).toBe("balance");
    expect(
      sparklineSeriesOf(sparkline({ key: "income_vs_expense_trend", metrics: ["expense"] })),
    ).toBe("expense");
    expect(
      sparklineSeriesOf(
        sparkline({
          key: "cashflow_by_category",
          metrics: ["net"],
          filters: { lookback: 6, category_id: "cat_groceries" },
        }),
      ),
    ).toBe("category");
    expect(sparklineSeriesOf(sparkline({ key: "top_merchants_by_volume" }))).toBeNull();
  });

  it("changes the series and keeps the grain, the lookback and the title", () => {
    const widget = { ...sparkline({ dimensions: ["week"] }), style: { title: "Trend" } };
    const next = withSparklineSeries(widget, "income");
    expect(next.datasource).toEqual({
      key: "income_vs_expense_trend",
      dimensions: ["week"],
      metrics: ["income"],
      filters: { exclude_internal: true, lookback: 12 },
    });
    expect(next.style?.title).toBe("Trend");
  });

  it("adds the category filter for the fifth and drops it for the other four", () => {
    const category = withSparklineSeries(sparkline(), "category", "cat_groceries");
    expect(category.datasource?.key).toBe("cashflow_by_category");
    expect(category.datasource?.filters.category_id).toBe("cat_groceries");
    const back = withSparklineSeries(category, "net");
    expect(back.datasource?.filters.category_id).toBeUndefined();
  });

  it("offers the categories once the fifth series is chosen, in her C2 picker (#1388)", () => {
    const onChange = vi.fn();
    const { container } = renderWithI18n(
      <WidgetPropertiesPanel
        widget={sparkline({
          key: "cashflow_by_category",
          metrics: ["net"],
          filters: { lookback: 12, category_id: "" },
        })}
        onChange={onChange}
        categories={[{ id: "cat_groceries", name: "Groceries", parent_id: null } as CategoryRead]}
      />,
    );
    expect(labelsOf(container)).toContain(B.sparkline.category);
    // The trigger stands inside the field's <label>, so it is found by what it reads.
    fireEvent.click(screen.getByText(B.sparkline.pickCategory).closest("button")!);
    fireEvent.click(screen.getByRole("button", { name: /^Groceries/ }));
    const next = onChange.mock.calls[0]![0] as ReportTemplateWidget;
    expect(next.datasource?.filters.category_id).toBe("cat_groceries");
  });
});
