/**
 * The rule that decides whether a resolved report survives an edit.
 *
 * The component test beside this one proves the reader sees the effect; this one pins the claims
 * the module's docstring makes, each of which is a statement about the BACKEND: that the resolver
 * reads four fields per widget and no others. Every case below is one of those claims.
 */
import { describe, expect, it } from "vitest";

import { planResolution, widgetAnswerState, widgetQuestion } from "./resolution-scope";
import type { ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";

function widget(id: string, over: Partial<ReportTemplateWidget> = {}): ReportTemplateWidget {
  return {
    id,
    type: "line",
    datasource: {
      key: "income_vs_expense_trend",
      dimensions: ["month"],
      metrics: ["income", "expense"],
      filters: { exclude_internal: true, currency: "EUR" },
    },
    style: { title: `Chart ${id}` },
    ...over,
  };
}

function config(widgets: ReportTemplateWidget[]): ReportTemplateConfig {
  return {
    widgets,
    layout: widgets.map((w, i) => ({ widgetId: w.id, x: 0, y: i * 4, w: 6, h: 4 })),
  };
}

function resolved(widgets: ReportTemplateWidget[]) {
  return {
    config: config(widgets),
    widgets: widgets.map((w) => ({
      widget_id: w.id,
      widget_type: w.type,
      datasource_key: w.datasource!.key,
      dataset: [{ month: "2026-01", income: 100, expense: 60 }],
    })),
  };
}

describe("carrying a resolved report across an edit", () => {
  it("carries a delete, keeping only what remains", () => {
    const before = resolved([widget("w1"), widget("w2")]);
    const plan = planResolution(before, config([widget("w1")]));
    expect(plan.needsResolve).toEqual([]);
    expect(plan.carried.map((w) => w.widget_id)).toEqual(["w1"]);
  });

  it("carries a reorder, and the datasets follow the new order", () => {
    const before = resolved([widget("w1"), widget("w2")]);
    const plan = planResolution(before, config([widget("w2"), widget("w1")]));
    expect(plan.needsResolve).toEqual([]);
    expect(plan.carried.map((w) => w.widget_id)).toEqual(["w2", "w1"]);
  });

  it("carries a retitle, because the resolver never reads style", () => {
    const before = resolved([widget("w1")]);
    const plan = planResolution(before, config([widget("w1", { style: { title: "Renamed" } })]));
    expect(plan.needsResolve).toEqual([]);
  });

  it("carries a chart-type change and repoints the type, because the resolver only echoes it", () => {
    const before = resolved([widget("w1")]);
    const plan = planResolution(before, config([widget("w1", { type: "bar" })]));
    expect(plan.needsResolve).toEqual([]);
    expect(plan.carried[0]?.widget_type).toBe("bar");
    expect(plan.carried[0]?.dataset).toHaveLength(1);
  });

  it("is not fooled by the order of filter keys", () => {
    const a = widget("w1", {
      datasource: { key: "k", dimensions: ["month"], metrics: ["net"], filters: { a: 1, b: 2 } },
    });
    const b = widget("w1", {
      datasource: { key: "k", dimensions: ["month"], metrics: ["net"], filters: { b: 2, a: 1 } },
    });
    expect(widgetQuestion(a)).toBe(widgetQuestion(b));
    expect(planResolution(resolved([a]), config([b])).needsResolve).toEqual([]);
  });

  it("refuses a changed metric", () => {
    const before = resolved([widget("w1")]);
    const changed = widget("w1", {
      datasource: {
        key: "income_vs_expense_trend",
        dimensions: ["month"],
        metrics: ["net"],
        filters: { exclude_internal: true, currency: "EUR" },
      },
    });
    expect(planResolution(before, config([changed])).needsResolve).toEqual(["w1"]);
  });

  it("refuses a changed datasource", () => {
    const before = resolved([widget("w1")]);
    const changed = widget("w1", {
      datasource: {
        key: "net_worth_history",
        dimensions: ["month"],
        metrics: ["income", "expense"],
        filters: { exclude_internal: true, currency: "EUR" },
      },
    });
    expect(planResolution(before, config([changed])).needsResolve).toEqual(["w1"]);
  });

  it("refuses a changed filter value, which is the one a reader would never see coming", () => {
    const before = resolved([widget("w1")]);
    const changed = widget("w1", {
      datasource: {
        key: "income_vs_expense_trend",
        dimensions: ["month"],
        metrics: ["income", "expense"],
        filters: { exclude_internal: false, currency: "EUR" },
      },
    });
    expect(planResolution(before, config([changed])).needsResolve).toEqual(["w1"]);
  });

  it("refuses a widget nobody has resolved", () => {
    const before = resolved([widget("w1")]);
    const plan = planResolution(before, config([widget("w1"), widget("w2")]));
    expect(plan.needsResolve).toEqual(["w2"]);
  });
});

/* ── The period is part of the question ─────────────────────────────────────────────────────────
 *
 * Held by NOTHING, found by an invariant sweep of this surface. Every case above varies the
 * widget and
 * holds the period fixed, so the four-field comparison is well covered and the fifth — the window
 * the figures were resolved for — is not covered at all.
 *
 * It is the fifth that produced a real wrong number: `generateReport` wrote the new period into
 * state BEFORE awaiting the resolve, so for the whole duration of every regenerate the reader saw
 * last period's figures under this period's dates. A block that keeps answering across a period
 * change is that defect made permanent. */
describe("a period change is a different question", () => {
  const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };
  const w = widget("w1");
  const stamped = {
    widget_id: "w1",
    widget_type: w.type,
    datasource_key: w.datasource!.key,
    dataset: [{ month: "2026-01", income: 100, expense: 60 }],
    question: {
      datasource_key: w.datasource!.key,
      dimensions: w.datasource!.dimensions,
      metrics: w.datasource!.metrics,
      filters: w.datasource!.filters,
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
      scope: null,
    },
  } as unknown as Parameters<typeof widgetAnswerState>[1];

  it("still answers when the window has not moved", () => {
    /* The inversion, stated: without this the two below would pass against a function that
       always returns "stale". */
    expect(widgetAnswerState(w, stamped, PERIOD)).toBe("answers");
  });

  it("goes stale when the window's start moves", () => {
    expect(widgetAnswerState(w, stamped, { ...PERIOD, fromDate: "2025-12-01" })).toBe("stale");
  });

  it("goes stale when only the end moves, which is the half a reader never sees coming", () => {
    expect(widgetAnswerState(w, stamped, { ...PERIOD, toDate: "2026-02-28" })).toBe("stale");
  });
});
