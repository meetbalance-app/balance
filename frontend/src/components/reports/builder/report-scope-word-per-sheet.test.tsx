/**
 * The scope word on the sheets themselves — her A8, reading (a), on the canvas.
 *
 * `scope-word-inheritance.test.ts` beside this file pins the RULE as a pure function, every clause
 * of it. This one pins the WIRING: that the canvas asks the rule per sheet and hands the answer to
 * the block, rather than each block deciding for itself. Both are needed, and the second is the one
 * that would have caught what was actually shipped — the rule can be perfect while the chip is
 * still drawn unconditionally in the header, which is exactly what it was until now.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { LayoutGridCanvas } from "./layout-grid-canvas";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-08-01", toDate: "2026-08-31" };

/** `pages` is the assignment itself, so this puts exactly these blocks on that sheet. */
function configOf(sheets: string[][]): ReportTemplateConfig {
  const ids = sheets.flat();
  return {
    pages: sheets,
    layout: ids.map((id, i) => ({ widgetId: id, x: 0, y: i * 4, w: 12, h: 4 })),
    widgets: ids.map((id) => ({
      id,
      type: "kpi",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["net"],
        filters: {},
      },
      style: { title: `Block ${id}` },
    })),
  } as unknown as ReportTemplateConfig;
}

const SCOPES = {
  cashflow: {
    name: "cashflow",
    restricts_accounts: true,
    account_ids: ["a1"],
    account_names: ["Betaalrekening"],
  },
  spend: {
    name: "spend",
    restricts_accounts: true,
    account_ids: ["a1"],
    account_names: ["Betaalrekening"],
  },
} as const;

function answers(ids: string[], scopeOf: (id: string) => unknown): ReportResolvedWidget[] {
  return ids.map(
    (id) =>
      ({
        widget_id: id,
        /* THE QUESTION HAS TO MATCH THE WIDGET'S OWN, or `widgetAnswerState` says "stale" and no
           chip is drawn at all — the chip is only ever on a block that ANSWERS. */
        question: {
          datasource_key: "cashflow_by_category",
          dimensions: ["category"],
          metrics: ["net"],
          filters: {},
          from_date: PERIOD.fromDate,
          to_date: PERIOD.toDate,
          scope: scopeOf(id),
        },
        dataset: [{ category: "Groceries", net: -120 }],
      }) as unknown as ReportResolvedWidget,
  );
}

function canvas(sheets: string[][], scopeOf: (id: string) => unknown) {
  const config = configOf(sheets);
  return renderWithI18n(
    <LayoutGridCanvas
      config={config}
      resolvedWidgets={answers(sheets.flat(), scopeOf)}
      period={PERIOD}
      cover={false}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

const chipsOnSheet = (root: Element, sheet: number) =>
  root.querySelectorAll(`[data-paper-page="${sheet}"] [data-scope-chip]`).length;

describe("the scope word on the sheets", () => {
  it("stands once on a sheet whose blocks share a scope", () => {
    const { container, unmount } = canvas([["w1", "w2", "w3"]], () => SCOPES.cashflow);
    expect(chipsOnSheet(container, 1), "one introducer, two heirs").toBe(1);
    unmount();
  });

  it("stands again on the next sheet — a page out of a stack says what it counted", () => {
    const { container, unmount } = canvas(
      [
        ["w1", "w2"],
        ["w3", "w4"],
      ],
      () => SCOPES.cashflow,
    );
    expect(chipsOnSheet(container, 1)).toBe(1);
    expect(chipsOnSheet(container, 2), "reading (a): per sheet, not per report").toBe(1);
    unmount();
  });

  it("a block with another scope carries its own word beside the inherited one", () => {
    const { container, unmount } = canvas([["w1", "w2", "w3"]], (id) =>
      id === "w2" ? SCOPES.spend : SCOPES.cashflow,
    );
    /* w1 introduces cashflow, w2 introduces spend, w3 introduces cashflow again — nothing was
       carrying it after w2. Three words on one sheet, and each says something different. */
    expect(chipsOnSheet(container, 1)).toBe(3);
    unmount();
  });
});
