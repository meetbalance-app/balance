/**
 * Six of her paper rules that the sheet did not yet keep (#789, blok 4 — the inventory of
 * 20 September 2026, rows VB-32, L3-31, L45-35, L8-42, VB-20, L45-04).
 *
 * - §20: a block with no title of its own carries the default name of its type on paper — the
 *   word the canvas shows — never its id ("w1") and never "Untitled";
 * - J11: an axis tick is carrying text and stands on her token `--c-axis-tick`, not on the
 *   dashboard's 0.85-alpha derivative;
 * - R21: at 10.5 it is always body type — the values riding the bars and the donut legend's
 *   figures lose the serif (`num`) and keep their tabular width;
 * - §26.2: the legend says how many items Other holds ("Other · 5 items");
 * - s4 #118: a category nobody budgeted prints "no budget" in the budget cell — not zero, and
 *   not the not-measured mark, which stays on variance and utilisation;
 * - §26.4 (s4 #44): a previous period of € 0,00 has no percentage; the mark stands, and the
 *   absolute difference stands beside it.
 *
 * LANDED: APPLY-789-PAPER repaired the sheet and turned these from `it.fails` into `it` (the #1116
 * contract). Every case below was run unmarked first and failed on the assertion its rule names.
 */
import type { ReactElement, ReactNode } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";
import en from "@/lib/i18n/messages/en.json";
import { formatEur } from "@/lib/utils";
import { GeneratedWidgetVisualization, ReportPrintDocument } from "./report-print-document";

/* THE AXES AND THE LABELS AS PROPS. recharts draws nothing measurable in jsdom; what the sheet
   hands each axis (`tick`) and each value label (`className`, `fill`) is the claim under test, so
   the mock writes those props onto the DOM where a test can read them. */
vi.mock("recharts", async (importOriginal) => {
  const React = await import("react");
  const actual = (await importOriginal()) as Record<string, unknown>;
  const passthrough = (name: string) => {
    const Comp = ({ children }: { children?: ReactNode }) =>
      React.createElement("div", { "data-chart": name }, children);
    Comp.displayName = name;
    return Comp;
  };
  // A tick is the props recharts draws it with, or an element carrying them (an amount axis's
  // tick, #2128): the fill is read off either.
  const Axis = (name: string) => {
    const Comp = ({
      tick,
    }: {
      tick?: { fill?: string } | ReactElement<{ fill?: string }> | boolean;
    }) => {
      const props = React.isValidElement<{ fill?: string }>(tick) ? tick.props : tick;
      return React.createElement("div", {
        "data-chart": name,
        "data-tick-fill": typeof props === "object" && props ? (props.fill ?? "") : "",
      });
    };
    Comp.displayName = name;
    return Comp;
  };
  const LabelList = ({ className, fill }: { className?: string; fill?: string }) =>
    React.createElement("div", {
      "data-chart": "LabelList",
      "data-class": className ?? "",
      "data-fill": fill ?? "",
    });
  LabelList.displayName = "LabelList";
  return {
    ...actual,
    ResponsiveContainer: passthrough("ResponsiveContainer"),
    BarChart: passthrough("BarChart"),
    Bar: passthrough("Bar"),
    XAxis: Axis("XAxis"),
    YAxis: Axis("YAxis"),
    LabelList,
  };
});

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const untilApplyscript789 = it;

/** The dictionary value behind a dotted key, so the test asserts the sentence the reader gets. */
function message(key: string, vars: Record<string, string | number> = {}): string {
  const value = key
    .split(".")
    .reduce<unknown>((node, part) => (node as Record<string, unknown>)[part], en);
  if (typeof value !== "string") throw new Error(`${key} is not a string in en.json`);
  return Object.entries(vars).reduce((text, [k, v]) => text.replace(`{${k}}`, String(v)), value);
}

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-03-31" };

function widgetOf(
  id: string,
  type: ReportTemplateWidget["type"],
  key: string,
  dimensions: string[],
  metrics: string[],
  style: ReportTemplateWidget["style"] = {},
): ReportTemplateWidget {
  return { id, type, datasource: { key, dimensions, metrics, filters: {} }, style };
}

function resolvedOf(widget: ReportTemplateWidget, dataset: Record<string, unknown>[]) {
  return {
    widget_id: widget.id,
    widget_type: widget.type,
    datasource_key: widget.datasource!.key,
    dataset,
    question: {
      datasource_key: widget.datasource!.key,
      dimensions: widget.datasource!.dimensions ?? [],
      metrics: widget.datasource!.metrics ?? [],
      filters: {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
      scope: null,
    },
  } as unknown as ReportResolvedWidget;
}

function renderDocument(widgets: ReportTemplateWidget[], resolved: ReportResolvedWidget[]) {
  const config: ReportTemplateConfig = {
    layout: widgets.map((w, i) => ({ widgetId: w.id, x: 0, y: i * 4, w: 12, h: 4 })),
    widgets,
  };
  return renderWithI18n(
    <ReportPrintDocument
      config={config}
      resolvedWidgets={resolved}
      templateName="Board pack"
      templateDescription=""
      fromDate={PERIOD.fromDate}
      toDate={PERIOD.toDate}
      generatedAt="2026-04-01T10:00:00"
    />,
  );
}

function renderBlock(widget: ReportTemplateWidget, dataset: Record<string, unknown>[]) {
  return renderWithI18n(
    <GeneratedWidgetVisualization
      widget={widget}
      resolved={resolvedOf(widget, dataset)}
      period={PERIOD}
      surface="paper"
    />,
  );
}

const BAR = widgetOf("b1", "bar", "cashflow_by_category", ["month"], ["income", "expense"], {
  title: "Block",
  barValues: true,
});
const BAR_ROWS = [
  { month: "2026-01", income: 100, expense: 60 },
  { month: "2026-02", income: 120, expense: 70 },
];

describe("a block with no title of its own (her §20 on paper)", () => {
  untilApplyscript789("carries the default name of its type, never its id", () => {
    const untitled = widgetOf("w1", "table", "top_categories_by_spend", ["category"], ["expense"]);
    const { container, unmount } = renderDocument(
      [untitled],
      [resolvedOf(untitled, [{ category: "Rent", expense: 900 }])],
    );
    const head = container.querySelector(".report-print-widget h4");
    expect(head?.textContent, "the section head is the type's word").toContain(
      message("reports.builderUi.widgetType.table.label"),
    );
    expect(container.textContent).not.toContain("w1");
    expect(container.textContent).not.toContain("Untitled");
    unmount();
  });
});

describe("the axis tick (her J11)", () => {
  untilApplyscript789("stands on her token, on every axis of a bar", () => {
    const { container, unmount } = renderBlock(BAR, BAR_ROWS);
    const axes = Array.from(container.querySelectorAll("[data-tick-fill]"));
    expect(axes.length, "an axis was drawn at all").toBeGreaterThanOrEqual(2);
    for (const axis of axes) {
      expect(axis.getAttribute("data-tick-fill")).toBe("rgb(var(--c-axis-tick))");
    }
    unmount();
  });
});

describe("caption-size figures are body type (her R21)", () => {
  untilApplyscript789("the values riding the bars carry tabular figures and no serif", () => {
    const { container, unmount } = renderBlock(BAR, BAR_ROWS);
    const labels = Array.from(container.querySelectorAll('[data-chart="LabelList"]'));
    expect(labels, "one value label per drawn series").toHaveLength(2);
    for (const label of labels) {
      const classes = (label.getAttribute("data-class") ?? "").split(/\s+/);
      expect(classes, "tabular, so the row keeps one width").toContain("tabular-nums");
      expect(classes, "and never the serif at 10.5").not.toContain("num");
      expect(label.getAttribute("data-fill")).toBe("rgb(var(--c-axis-tick))");
    }
    unmount();
  });

  untilApplyscript789("the donut legend's figures carry tabular figures and no serif", () => {
    const pie = widgetOf("p1", "pie", "top_categories_by_spend", ["category"], ["expense"], {
      title: "Where it went",
    });
    const { container, unmount } = renderBlock(pie, [
      { category: "Rent", expense: 900 },
      { category: "Food", expense: 300 },
    ]);
    const values = Array.from(container.querySelectorAll("[data-legend-value]"));
    expect(values.length, "a legend figure was drawn at all").toBeGreaterThanOrEqual(2);
    for (const value of values) {
      expect(Array.from(value.classList)).toContain("tabular-nums");
      expect(Array.from(value.classList)).not.toContain("num");
    }
    unmount();
  });
});

describe("the legend's Other (her §26.2)", () => {
  untilApplyscript789("says how many items it holds", () => {
    const pie = widgetOf("p1", "pie", "top_categories_by_spend", ["category"], ["expense"], {
      title: "Where it went",
    });
    /* Nine categories, cap five: four named and Other holding the other five. */
    const { container, unmount } = renderBlock(
      pie,
      Array.from({ length: 9 }, (_, i) => ({ category: `Cat ${i}`, expense: 100 - i })),
    );
    const labels = Array.from(container.querySelectorAll(".report-chart-legend-label")).map(
      (el) => el.textContent,
    );
    expect(labels).toHaveLength(5);
    expect(labels.at(-1)).toBe(
      message("reports.builderUi.paper.otherCount_plural", { other: "Other", count: 5 }),
    );
    unmount();
  });
});

describe("a category nobody budgeted (her s4 #118)", () => {
  untilApplyscript789(
    "prints 'no budget' in the budget cell, and her mark on what was not measured",
    () => {
      const table = widgetOf(
        "t1",
        "table",
        "budget_vs_actual_envelope",
        ["category"],
        ["budget", "actual", "variance", "utilization_pct"],
        { title: "Budget" },
      );
      const { container, unmount } = renderBlock(table, [
        { category: "Rent", budget: 1000, actual: 900, variance: 100, utilization_pct: 90 },
        { category: "Gifts", budget: null, actual: 40, variance: null, utilization_pct: null },
      ]);
      const rows = Array.from(container.querySelectorAll("tbody tr")).map((tr) =>
        Array.from(tr.querySelectorAll("td")).map((td) => (td.textContent ?? "").trim()),
      );
      const gifts = rows.find((cells) => cells[0] === "Gifts");
      expect(gifts, "the unbudgeted row is on the page").toBeDefined();
      expect(gifts?.[1], "the budget cell says it in words").toBe(
        message("reports.builderUi.paper.noBudget"),
      );
      expect(gifts?.[2]).toBe(formatEur(40, "exact"));
      expect(gifts?.[3], "variance was not measured").toBe("—");
      expect(gifts?.[4], "nor utilisation").toBe("—");
      unmount();
    },
  );
});

describe("a previous period of nothing (her §26.4)", () => {
  untilApplyscript789("keeps the mark and puts the absolute difference beside it", () => {
    const statement = widgetOf("s1", "statement", "profit_loss", ["line"], ["amount"], {
      title: "Profit and loss",
      compareColumn: true,
    });
    const { container, unmount } = renderBlock(statement, [
      {
        group: "income",
        kind: "line",
        label: "Salary",
        amount: 250,
        previous: 0,
        delta: 250,
        delta_pct: null,
      },
      {
        group: "income",
        kind: "total",
        label: "Total income",
        amount: 250,
        previous: 200,
        delta: 50,
        delta_pct: 25,
      },
    ]);
    const cells = Array.from(container.querySelectorAll("[data-statement-compare]")).map((td) =>
      (td.textContent ?? "").trim(),
    );
    expect(cells).toHaveLength(2);
    expect(cells[0], "the mark stands").toContain("—");
    expect(cells[0], "and the difference beside it, with its sign").toContain(
      formatEur(250, "exact", "EUR", true),
    );
    expect(
      container.querySelector("[data-statement-undivided-delta]")?.className,
      "the figure is in the figure face; the mark is not",
    ).toContain("num");
    expect(cells[1], "a measurable comparison is unchanged").toContain("25");
    unmount();
  });
});
