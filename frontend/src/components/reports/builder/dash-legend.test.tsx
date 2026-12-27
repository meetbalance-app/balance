/**
 * HER F13 — the legend under the not-measured mark — held against the page it describes.
 *
 * `blockPrintsNotMeasured` decides two things at once: whether the canvas RESERVES a line under a
 * block, and whether the block DRAWS one. Both read the same function, so the sheet and the card
 * cannot disagree with each other; what they can still do is disagree with the drawer, which
 * decides on its own, branch by branch, whether a figure prints as `—`. So the first half of this
 * file renders each branch through the real drawer and asks the DOM the same question the helper
 * answers. A helper tested only against fixtures of its own shape would be green about nothing
 * (`toets-functie-tegen-zichzelf`).
 */
import { act } from "react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import { NOT_MEASURED } from "@/lib/utils";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";

import { blockPrintsNotMeasured } from "./block-footnotes";
import { GeneratedWidgetVisualization } from "./report-print-document";
import { BLOCK_FOOTNOTE_HEIGHT, layoutFittedToRows, rowsThatFit } from "./report-paper";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => ({})),
    reset: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  const mocked = Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)]));
  return mocked;
});

import * as useApi from "@/hooks/use-api";

import { ReportBuilderStudio } from "./report-builder-studio";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/accounts": NO_ANSWER,
    "/api/v1/categories": NO_ANSWER,
    "/api/v1/region": NO_ANSWER,
  }),
);

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

type Rows = Array<Record<string, unknown>>;

function block(
  type: ReportTemplateWidget["type"],
  metrics: string[],
  style: Record<string, unknown> = {},
  dimensions: string[] = ["month"],
): ReportTemplateWidget {
  return {
    id: "b1",
    type,
    datasource: { key: "cashflow_by_category", dimensions, metrics, filters: {} },
    style: { title: "Block", ...style },
  };
}

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-03-31" };

/** An answer that ANSWERS: its question is the block's own, over the period, else it is stale. */
function answer(
  widget: ReportTemplateWidget,
  dataset: Rows,
  totals?: Record<string, number>,
): ReportResolvedWidget {
  return {
    widget_id: widget.id,
    widget_type: widget.type,
    datasource_key: widget.datasource!.key,
    dataset,
    question: {
      datasource_key: widget.datasource!.key,
      dimensions: widget.datasource!.dimensions ?? [],
      metrics: widget.datasource!.metrics ?? [],
      filters: widget.datasource!.filters ?? {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
      ...(totals ? { totals } : {}),
    } as ReportResolvedWidget["question"],
  };
}

/**
 * Whether the drawer put her mark on the paper — the only reading that counts.
 *
 * AN ELEMENT THAT HOLDS THE MARK ALONE, not any text with a dash in it: the block's own sentences
 * ("the other 3 — € 12,00", the stale notice) carry a dash as punctuation, and her mark stands in
 * the place of a figure, by itself.
 */
function paperPrintsTheMark(
  widget: ReportTemplateWidget,
  resolved: ReportResolvedWidget,
  period = PERIOD,
) {
  const view = renderWithI18n(
    <GeneratedWidgetVisualization
      widget={widget}
      resolved={resolved}
      period={period}
      surface="paper"
    />,
  );
  const printed = Array.from(view.container.querySelectorAll("*")).some((el) => {
    const own = Array.from(el.childNodes)
      .filter((node) => node.nodeType === Node.TEXT_NODE)
      .map((node) => node.textContent ?? "")
      .join("")
      .trim();
    return own === NOT_MEASURED;
  });
  view.unmount();
  return printed;
}

const MONTHS: Rows = [
  { month: "2026-01", income: 100, expense: 60, net: 40 },
  { month: "2026-02", income: 120, expense: 70, net: 50 },
];
const WITH_A_HOLE: Rows = [
  { month: "2026-01", income: 100, expense: 60, net: 40 },
  { month: "2026-02", income: null, expense: 70, net: null },
];

/**
 * Every branch, both ways: a block that prints the mark and the same block that does not. The
 * expectation is not written down as true/false — it is read off the rendered block, and the
 * helper has to say the same. A branch where the two part ways is the finding.
 */
const CASES: Array<{ name: string; widget: ReportTemplateWidget; resolved: ReportResolvedWidget }> =
  [
    {
      name: "kpi over whole rows",
      widget: block("kpi", ["income"]),
      resolved: answer(block("kpi", ["income"]), MONTHS),
    },
    {
      name: "kpi with a hole in its sum",
      widget: block("kpi", ["income"]),
      resolved: answer(block("kpi", ["income"]), WITH_A_HOLE),
    },
    {
      name: "kpi with a hole but a stamped whole",
      widget: block("kpi", ["income"]),
      resolved: answer(block("kpi", ["income"]), WITH_A_HOLE, { income: 220 }),
    },
    {
      name: "custom kpi count over holes",
      widget: block("custom_kpi", ["income"], { aggregation: "count", format: "number" }),
      resolved: answer(block("custom_kpi", ["income"]), WITH_A_HOLE),
    },
    {
      name: "custom kpi latest that is a hole",
      widget: block("custom_kpi", ["income"], { aggregation: "latest" }),
      resolved: answer(block("custom_kpi", ["income"]), WITH_A_HOLE),
    },
    {
      name: "statement with a line it could not measure",
      widget: block("statement", ["amount"]),
      resolved: answer(block("statement", ["amount"]), [
        { group: "income", kind: "line", label: "Salary", amount: 3000, signed: false },
        { group: "income", kind: "line", label: "Abroad", amount: null, signed: false },
        { group: "income", kind: "total", label: "Total income", amount: 3000, signed: false },
      ]),
    },
    {
      name: "statement that measured every line",
      widget: block("statement", ["amount"]),
      resolved: answer(block("statement", ["amount"]), [
        { group: "income", kind: "line", label: "Salary", amount: 3000, signed: false },
        { group: "income", kind: "total", label: "Total income", amount: 3000, signed: false },
      ]),
    },
    {
      name: "table whose total row lacks a stamp",
      widget: block("table", ["income"], { totalRow: true }),
      resolved: answer(block("table", ["income"]), MONTHS, {}),
    },
    {
      name: "table whose total row is stamped",
      widget: block("table", ["income"], { totalRow: true }),
      resolved: answer(block("table", ["income"]), MONTHS, { income: 220 }),
    },
    {
      name: "table without a total row",
      widget: block("table", ["income"]),
      resolved: answer(block("table", ["income"]), MONTHS),
    },
    {
      name: "bar whose caption cannot be summed",
      widget: block("bar", ["net"]),
      resolved: answer(block("bar", ["net"]), WITH_A_HOLE),
    },
    {
      name: "bar whose caption is stamped",
      widget: block("bar", ["net"]),
      resolved: answer(block("bar", ["net"]), WITH_A_HOLE, { net: 90 }),
    },
    {
      name: "line over whole rows",
      widget: block("line", ["income"]),
      resolved: answer(block("line", ["income"]), MONTHS),
    },
    {
      /* A READING, read at its last point (her 10 September): the planner stamps no sum for a
         stock, and that used to print `Vermogen —` under every net-worth line — which, with F13,
         would have put the legend under every household report. */
      name: "net worth line with no stamp reads its last point, no mark",
      widget: block("line", ["net_worth"]),
      resolved: answer(
        block("line", ["net_worth"]),
        [
          { month: "2026-01", net_worth: 27624.19 },
          { month: "2026-02", net_worth: 289764.93 },
        ],
        {},
      ),
    },
    {
      name: "pie names a hole under the ring with her mark",
      widget: block("pie", ["income"], {}, ["month"]),
      resolved: answer(block("pie", ["income"]), WITH_A_HOLE),
    },
    {
      name: "pie over whole rows",
      widget: block("pie", ["income"], {}, ["month"]),
      resolved: answer(block("pie", ["income"]), MONTHS),
    },
    {
      name: "note",
      widget: { id: "n", type: "note", style: { text: "Written" } },
      resolved: { widget_id: "n", widget_type: "note", datasource_key: "", dataset: [] },
    },
  ];

describe("her F13: the helper says what the drawer prints", () => {
  it.each(CASES)("$name", ({ widget, resolved }) => {
    expect(blockPrintsNotMeasured(widget, resolved, PERIOD)).toBe(
      paperPrintsTheMark(widget, resolved),
    );
  });

  it("reads the empty state as a sentence, never as a mark", () => {
    const widget = block("kpi", ["income"]);
    expect(blockPrintsNotMeasured(widget, answer(widget, []), PERIOD)).toBe(false);
    expect(blockPrintsNotMeasured(widget, undefined, PERIOD)).toBe(false);
  });

  it("reads a stale answer as a notice, never as a mark", () => {
    const widget = block("kpi", ["income"]);
    const stale = answer(widget, WITH_A_HOLE);
    const later = { fromDate: "2026-04-01", toDate: "2026-06-30" };
    // The same answer prints the mark over its own period, and a notice over another one.
    expect(paperPrintsTheMark(widget, stale)).toBe(true);
    expect(paperPrintsTheMark(widget, stale, later)).toBe(false);
    expect(blockPrintsNotMeasured(widget, stale, later)).toBe(false);
  });
});

describe("the line is reserved on the sheet, on every window of a split block", () => {
  it("takes its rows off each window and its height onto the last", () => {
    const cap = 14;
    expect(rowsThatFit(cap, BLOCK_FOOTNOTE_HEIGHT)).toBeLessThan(rowsThatFit(cap));
    const typeOf = () => "statement";
    const rows = 80;
    const bare = layoutFittedToRows(
      [{ widgetId: "s", x: 0, y: 0, w: 12, h: 4 }],
      typeOf,
      () => rows,
    );
    const withLine = layoutFittedToRows(
      [{ widgetId: "s", x: 0, y: 0, w: 12, h: 4 }],
      typeOf,
      () => rows,
      "a4",
      undefined,
      undefined,
      () => BLOCK_FOOTNOTE_HEIGHT,
    );
    expect(bare.length).toBeGreaterThan(1);
    // Every window but the last is a full sheet either way; what changes is how many rows it holds.
    const first = withLine[0]!;
    expect(first.rows!.to - first.rows!.from).toBeLessThan(bare[0]!.rows!.to - bare[0]!.rows!.from);
    // The windows still cover every row once.
    const covered = withLine.reduce((sum, slot) => sum + (slot.rows!.to - slot.rows!.from), 0);
    expect(covered).toBe(rows);
  });
});

/** One more tick, so an effect that fires on a changed config has landed before we look. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function click(el: Element | null | undefined, what: string) {
  if (!el) throw new Error(`no control to click: ${what}`);
  await act(async () => {
    (el as HTMLElement).click();
    await Promise.resolve();
  });
}

describe("the canvas draws the line under exactly the blocks the helper names", () => {
  it("once per block, and never under a block that printed no mark", async () => {
    /* EVERY BLOCK GETS THE SAME HOLE: `income` and `amount` unmeasured in the second row. Which
       blocks print a mark from that is the drawer's business — a tile summing income does, a
       count does not, a pie does not — and the helper has to name exactly those. */
    const widgetsSeen: ReportTemplateWidget[] = [];
    const answers = new Map<string, ReportResolvedWidget>();
    vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
      isPending: false,
      reset: vi.fn(),
      mutateAsync: vi.fn(async (payload: { config_json: { widgets: ReportTemplateWidget[] } }) => {
        const resolved = payload.config_json.widgets.map((w) => {
          widgetsSeen.push(w);
          const answered: ReportResolvedWidget = {
            widget_id: w.id,
            widget_type: w.type,
            datasource_key: w.datasource?.key ?? "",
            dataset: [
              {
                month: "2026-01",
                label: "A",
                category: "A",
                group: "income",
                kind: "line",
                income: 100,
                expense: 60,
                net: 40,
                amount: 100,
                budget: 90,
                actual: 80,
              },
              {
                month: "2026-02",
                label: "B",
                category: "B",
                group: "income",
                kind: "line",
                income: null,
                expense: 70,
                net: null,
                amount: null,
                budget: 90,
                actual: 80,
              },
            ],
          };
          answers.set(w.id, answered);
          return answered;
        });
        return {
          template_id: "t1",
          generated_at: "2026-08-27T12:00:00Z",
          warnings: [],
          fx_estimate_currencies: [],
          resolved_widgets: resolved,
        };
      }),
    } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);

    const studio = renderWithI18n(<ReportBuilderStudio />);
    await click(document.querySelector("article button.w-full.text-left"), "the first preset");
    await settle();

    const cards = Array.from(
      document.querySelectorAll<HTMLElement>("[data-paper-page] [data-widget-id]"),
    );
    if (cards.length === 0)
      throw new Error("no block was drawn on the paper — nothing was measured");
    let linesDrawn = 0;
    for (const card of cards) {
      const id = card.getAttribute("data-widget-id")!;
      const widget = widgetsSeen.find((w) => w.id === id);
      const resolved = answers.get(id);
      if (!widget || !resolved) continue;
      const lines = card.querySelectorAll("[data-dash-legend]").length;
      expect(lines, `block ${id} (${widget.type})`).toBe(
        blockPrintsNotMeasured(widget, resolved, null) ? 1 : 0,
      );
      linesDrawn += lines;
    }
    // ASSERT THE CASE EXISTS: a preset whose blocks all count would make the loop above vacuous.
    expect(
      linesDrawn,
      "at least one block on the first preset prints a mark from this hole",
    ).toBeGreaterThan(0);
    const line = document.querySelector("[data-dash-legend]")!;
    expect(line.textContent).toContain(NOT_MEASURED);
    // The zero is formatted, not typed: it has to read as money in the reader's language.
    expect(line.textContent).toMatch(/0[,.]00/);
    studio.unmount();
  });
});
