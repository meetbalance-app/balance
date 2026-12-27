import { describe, expect, it } from "vitest";

import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { appendixEntriesOf, appendixLayoutOf, appendixPopulation } from "./report-appendix";

/**
 * THE APPENDIX, AND THE DEFECT IT CAME BACK WITHOUT.
 *
 * The old appendix lived in `ReportPrintDocument` and announced `{rows} rows` in its caption while
 * printing `summary.rows.slice(0, 6)` — measured on 2 September at 11, 25 and 18 rows announced
 * against six printed each, with no line saying it had stopped. An appendix that exists to make
 * figures checkable and cannot itself be reconciled is worse than none.
 *
 * NOTHING HERE SLICES, and that is what these assertions are for: an entry hands the sheet's own
 * table renderer the WHOLE dataset, and the renderer's own rule about what the datasource did not
 * send (`total_rows`) is the only truncation anywhere on the page.
 */
const dataset = (n: number) =>
  Array.from({ length: n }, (_, index) => ({ category: `c${index}`, expense: index * 10 }));

function resolvedOf(rows: Record<string, ReportResolvedWidget>) {
  return (id: string) => rows[id];
}

const titleOf = (widget: { style?: Record<string, unknown> }) =>
  String(widget.style?.title ?? "untitled");

function configOf(
  entries: Array<{ id: string; type: string }>,
  order?: string[],
): ReportTemplateConfig {
  const ids = order ?? entries.map((entry) => entry.id);
  return {
    widgets: entries.map((entry) => ({
      id: entry.id,
      type: entry.type as never,
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
      },
      style: { title: `title of ${entry.id}`, totalRow: true },
    })),
    layout: ids.map((id, index) => ({ widgetId: id, x: 0, y: index, w: 12, h: 4 })),
  } as unknown as ReportTemplateConfig;
}

function answered(ids: string[], rows: number): Record<string, ReportResolvedWidget> {
  return Object.fromEntries(
    ids.map((id) => [
      id,
      {
        widget_id: id,
        widget_type: "pie",
        datasource_key: "top_categories_by_spend",
        dataset: dataset(rows),
      } as ReportResolvedWidget,
    ]),
  );
}

describe("which blocks get an appendix entry", () => {
  it("gives one to a block whose figures are a picture", () => {
    const config = configOf([{ id: "w1", type: "pie" }]);
    const entries = appendixEntriesOf(config, resolvedOf(answered(["w1"], 11)), titleOf);
    expect(entries).toHaveLength(1);
    expect(entries[0]!.sourceWidgetId).toBe("w1");
  });

  it("gives none to a table, a statement or a note — they print their own rows", () => {
    const config = configOf([
      { id: "w1", type: "table" },
      { id: "w2", type: "statement" },
      { id: "w3", type: "note" },
    ]);
    const entries = appendixEntriesOf(
      config,
      resolvedOf(answered(["w1", "w2", "w3"], 11)),
      titleOf,
    );
    expect(entries).toEqual([]);
  });

  it("gives none to a block that drew nothing — there is no figure to check", () => {
    const config = configOf([{ id: "w1", type: "pie" }]);
    expect(appendixEntriesOf(config, resolvedOf(answered(["w1"], 0)), titleOf)).toEqual([]);
    expect(appendixEntriesOf(config, () => undefined, titleOf)).toEqual([]);
  });

  it("follows the order the blocks stand on the paper, not the order they are stored", () => {
    /* THREE DIFFERENT QUESTIONS on purpose: blocks that ask ONE question share one entry (below),
       so three identical ones would collapse and this would be measuring the wrong thing. */
    const base = configOf(
      [
        { id: "a", type: "pie" },
        { id: "b", type: "line" },
        { id: "c", type: "bar" },
      ],
      ["c", "a", "b"],
    );
    const config = {
      ...base,
      widgets: base.widgets.map((widget, index) => ({
        ...widget,
        datasource: { ...widget.datasource, metrics: [`m${index}`] },
      })),
    } as typeof base;
    const entries = appendixEntriesOf(config, resolvedOf(answered(["a", "b", "c"], 4)), titleOf);
    expect(entries.map((entry) => entry.sourceWidgetId)).toEqual(["c", "a", "b"]);
  });
});

describe("what an entry is", () => {
  const config = configOf([{ id: "w1", type: "pie" }]);
  const entries = appendixEntriesOf(config, resolvedOf(answered(["w1"], 25)), titleOf);
  const entry = entries[0]!;

  it("hands the renderer every row it was given — nothing is sliced here", () => {
    expect(entry.resolved.dataset).toHaveLength(25);
  });

  it("is a table over the same question, so the sheet's own renderer draws it", () => {
    expect(entry.widget.type).toBe("table");
    expect(entry.widget.datasource).toEqual(config.widgets[0]!.datasource);
  });

  it("drops the total row", () => {
    /* A total computed from the rows the page was handed would contradict the omitted-value line
       right under it the moment the resolver capped the dataset. */
    expect(entry.widget.style?.totalRow).toBe(false);
  });

  it("carries an id no canvas block can collide with, and says whose reading it is", () => {
    expect(config.widgets.map((widget) => widget.id)).not.toContain(entry.id);
    expect(entry.resolved.widget_id).toBe(entry.id);
    expect(entry.sourceWidgetId).toBe("w1");
  });

  it("is laid out as one full-width slot per entry, stacked", () => {
    const layout = appendixLayoutOf(entries);
    expect(layout).toEqual([{ widgetId: entry.id, x: 0, y: 0, w: 12, h: 3 }]);
  });
});

describe("blocks that ask one question share one entry", () => {
  /* MEASURED ON `Winst & verlies` WITH A BLOCK ADDED, 3 September: three of its blocks read
     `income_vs_expense_trend` over the same months and metrics, so the appendix printed the same
     table three times, over two sheets, under a report that fitted on one. */
  const config = configOf([
    { id: "a", type: "pie" },
    { id: "b", type: "bar" },
    { id: "c", type: "line" },
  ]);

  it("draws the rows once and names every block they are behind", () => {
    const entries = appendixEntriesOf(config, resolvedOf(answered(["a", "b", "c"], 9)), titleOf);
    expect(entries).toHaveLength(1);
    expect(entries[0]!.sourceWidgetIds).toEqual(["a", "b", "c"]);
    for (const id of ["a", "b", "c"]) {
      expect(String(entries[0]!.widget.style?.title)).toContain(`title of ${id}`);
    }
  });

  it("keeps them apart when the question differs", () => {
    /* THE INVERSION: without it, an entry builder that always collapsed to one would pass above. */
    const twoQuestions = {
      ...config,
      widgets: config.widgets.map((widget, index) =>
        index === 1
          ? { ...widget, datasource: { ...widget.datasource, metrics: ["income"] } }
          : widget,
      ),
    } as typeof config;
    const entries = appendixEntriesOf(
      twoQuestions,
      resolvedOf(answered(["a", "b", "c"], 9)),
      titleOf,
    );
    expect(entries).toHaveLength(2);
    expect(entries.map((entry) => entry.sourceWidgetIds)).toEqual([["a", "c"], ["b"]]);
  });
});

describe("an entry whose figures another entry already prints", () => {
  /* MEASURED ON `Winst & verlies`, 3 September: its bar reads `income_vs_expense_trend` for
     [income, expense, net] and its two key figures read the same source and grouping for [net] and
     [income]. Three questions, three tables of ONE ROW each, for three numbers already printed side
     by side in the table above them. */
  function widget(id: string, type: string, metrics: string[]) {
    return {
      id,
      type,
      datasource: { key: "income_vs_expense_trend", dimensions: ["month"], metrics },
      style: { title: `title of ${id}` },
    };
  }
  const config = {
    widgets: [
      widget("bar", "bar", ["income", "expense", "net"]),
      widget("kpiNet", "kpi", ["net"]),
      widget("kpiIncome", "kpi", ["income"]),
    ],
    layout: ["bar", "kpiNet", "kpiIncome"].map((id, index) => ({
      widgetId: id,
      x: 0,
      y: index,
      w: 12,
      h: 4,
    })),
  } as unknown as ReportTemplateConfig;

  const row = { month: "2026-08", income: 4520, expense: 3415, net: 1105 };
  const resolved = (id: string) =>
    ({
      widget_id: id,
      widget_type: "bar",
      datasource_key: "income_vs_expense_trend",
      dataset: [row],
    }) as ReportResolvedWidget;

  it("is folded into it, and named on it", () => {
    const entries = appendixEntriesOf(config, resolved, titleOf);
    expect(entries).toHaveLength(1);
    expect(entries[0]!.sourceWidgetIds).toEqual(["bar", "kpiNet", "kpiIncome"]);
    expect(String(entries[0]!.widget.style?.title)).toContain("title of kpiNet");
  });

  it("is NOT folded when the standing table does not carry its column", () => {
    /* THE INVERSION. A block asking for a metric the standing dataset has no column for keeps its
       own entry — otherwise the appendix would send a reader to a table without their figure. */
    const other = {
      ...config,
      widgets: [
        config.widgets[0]!,
        {
          ...config.widgets[1]!,
          datasource: { ...config.widgets[1]!.datasource, metrics: ["savings_rate"] },
        },
      ],
      layout: config.layout.slice(0, 2),
    } as unknown as ReportTemplateConfig;
    const entries = appendixEntriesOf(other, resolved, titleOf);
    expect(entries).toHaveLength(2);
  });

  it("is NOT folded when the two tables hold a different number of rows", () => {
    /* A table of one month cannot stand in for a series of twelve, however well its columns line
       up: the figure the reader wants to check may be on a row that is not there. */
    const twelve = Array.from({ length: 12 }, (_, index) => ({
      ...row,
      month: `2026-${index + 1}`,
    }));
    const mixed = (id: string) =>
      ({
        widget_id: id,
        widget_type: "bar",
        datasource_key: "income_vs_expense_trend",
        dataset: id === "bar" ? twelve : [row],
      }) as ReportResolvedWidget;
    const entries = appendixEntriesOf(config, mixed, titleOf);
    expect(entries.length).toBeGreaterThan(1);
  });
});

describe("what an appendix sentence may call the population", () => {
  /* RULE 45 (#788). The send route's appendix line said `{rows} rows` over the rows it was
     handed — 500 of a datasource holding 2,617 — and the only cut it named was its own. */
  it("says the datasource's whole when it held more than it handed over", () => {
    expect(appendixPopulation({ total_rows: 2617 }, dataset(3))).toEqual({ shown: 3, total: 2617 });
  });

  it("falls back to the delivered count on a payload with no total, or one no larger", () => {
    expect(appendixPopulation(undefined, dataset(3))).toEqual({ shown: 3, total: 3 });
    expect(appendixPopulation({}, dataset(3))).toEqual({ shown: 3, total: 3 });
    expect(appendixPopulation({ total_rows: null }, dataset(3))).toEqual({ shown: 3, total: 3 });
    expect(appendixPopulation({ total_rows: 3 }, dataset(3))).toEqual({ shown: 3, total: 3 });
    expect(appendixPopulation({ total_rows: 2 }, dataset(3))).toEqual({ shown: 3, total: 3 });
  });

  it("claims nothing for a block handed nothing — a refused block contributes nothing", () => {
    expect(appendixPopulation({ total_rows: 2617 }, [])).toEqual({ shown: 0, total: 0 });
  });
});
