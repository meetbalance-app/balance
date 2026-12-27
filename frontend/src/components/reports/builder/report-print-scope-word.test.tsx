/**
 * The scope word on the MAILED page — rule 1 on the one route that has no sheets, and rule 64's
 * paper half. Every subscription PDF is printed from `ReportTemplatePrint` over
 * `ReportPrintDocument`, where "the block is the sheet" (her A8, last sentence): each block that
 * answers carries its own word beside its title, in the text and never hover-only — the form she
 * refused, because a word only the pointer finds is how a card repayment stayed counted as income
 * for eight months (#642). The saved PDF is the canvas itself, held per sheet by
 * report-scope-word-per-sheet.test.tsx; nothing rendered this route and read the word.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";
import type { ReportResolvedWidget, ReportTemplateConfig, ReportWidgetScope } from "@/lib/types";
import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";
import { widgetAnswerState } from "./resolution-scope";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-08-01", toDate: "2026-08-31" };

/** Two blocks that count transactions under the same scope, and one that reads none at all. */
const CONFIG: ReportTemplateConfig = {
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "w2", x: 0, y: 4, w: 12, h: 4 },
    { widgetId: "w3", x: 0, y: 8, w: 12, h: 4 },
  ],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["net"],
        filters: {},
      },
      style: { title: "What left the account" },
    },
    {
      id: "w2",
      type: "table",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["net"],
        filters: {},
      },
      style: { title: "The same rows, once more" },
    },
    {
      id: "w3",
      type: "table",
      datasource: {
        key: "net_worth_history",
        dimensions: ["month"],
        metrics: ["net_worth"],
        filters: {},
      },
      style: { title: "Net worth over the month" },
    },
  ],
};

const CASHFLOW: ReportWidgetScope = {
  name: "cashflow",
  excludes_internal_transfers: true,
  excludes_duplicates: true,
  excludes_own_counterparties: true,
  excludes_cashflow_excluded_categories: true,
  restricts_accounts: true,
  account_ids: ["a1"],
  account_names: ["Current account"],
};

/**
 * THE QUESTION HAS TO MATCH THE WIDGET'S OWN, period included, or `widgetAnswerState` says "stale"
 * and no chip is drawn at all — the word only ever stands on a block that answers. `w1Metrics` is
 * the lever for the negative control: move it and w1's rows answer another question.
 */
function answers(w1Metrics: string[] = ["net"]): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "cashflow_by_category",
      total_rows: 1,
      question: {
        datasource_key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: w1Metrics,
        filters: {},
        from_date: PERIOD.fromDate,
        to_date: PERIOD.toDate,
        scope: CASHFLOW,
      },
      dataset: [{ category: "Groceries", net: -120 }],
    },
    {
      widget_id: "w2",
      widget_type: "table",
      datasource_key: "cashflow_by_category",
      total_rows: 1,
      question: {
        datasource_key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["net"],
        filters: {},
        from_date: PERIOD.fromDate,
        to_date: PERIOD.toDate,
        scope: CASHFLOW,
      },
      dataset: [{ category: "Rent", net: -1425.5 }],
    },
    {
      widget_id: "w3",
      widget_type: "table",
      datasource_key: "net_worth_history",
      total_rows: 1,
      question: {
        datasource_key: "net_worth_history",
        dimensions: ["month"],
        metrics: ["net_worth"],
        filters: {},
        from_date: PERIOD.fromDate,
        to_date: PERIOD.toDate,
        scope: null,
      },
      dataset: [{ month: "2026-08", net_worth: 241500 }],
    },
  ];
}

/** The shape the headless page receives: what a render session stashes for the finisher. */
function payload(resolved: ReportResolvedWidget[]): RenderTemplatePayload {
  return {
    config: CONFIG,
    resolved_widgets: resolved,
    template_name: "Board pack",
    template_description: "One month, three blocks",
    from_date: PERIOD.fromDate,
    to_date: PERIOD.toDate,
    generated_at: "2026-09-01T08:00:00",
    locale: "en",
  };
}

function printRoot(): HTMLElement {
  const root = document.getElementById("report-builder-print-target");
  if (!root) throw new Error("the headless page mounted no print target at all");
  /* THE ANTI-VACUITY GUARD: a page that rendered nothing satisfies every "is null" below. */
  expect(root.getAttribute("data-report-template")).toBe("Board pack");
  expect(root.querySelectorAll("article.report-print-widget")).toHaveLength(3);
  return root;
}

/** The block's own article: `data-widget-id` stands once per block on this document, on it. */
function blockOf(root: ParentNode, id: string): HTMLElement {
  const block = root.querySelector<HTMLElement>(
    `article.report-print-widget[data-widget-id="${id}"]`,
  );
  if (!block) throw new Error(`block ${id} was not printed at all`);
  return block;
}

/** Its own head, and nothing outside it: the `h4` in the `header` the article itself holds. */
function headOf(block: HTMLElement): HTMLElement {
  const head = block.querySelector<HTMLElement>("header > h4");
  if (!head || head.parentElement?.parentElement !== block) {
    throw new Error(`block ${block.dataset.widgetId} printed no head of its own`);
  }
  return head;
}

const chipIn = (block: HTMLElement) => headOf(block).querySelector("[data-scope-chip]");

describe("the scope word on the mailed page", () => {
  it("stands in the block's own head, in the text and not only on hover, on every block that answers", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payload(answers())} />);
    const root = printRoot();

    /* BOTH blocks under the same scope carry the word: this route has no sheets, so the block is
       the sheet and no block is an heir. When this route gets the builder's pagination, the
       per-sheet rule of report-scope-word-per-sheet.test.tsx applies here and w2 loses its word —
       that is the intended red for that day, not a defect in this one. */
    for (const [id, title, row] of [
      ["w1", "What left the account", "Groceries"],
      ["w2", "The same rows, once more", "Rent"],
    ] as const) {
      const block = blockOf(root, id);
      /* THE INSTRUMENT: the block drew its rows, so the word stands beside an answer. */
      expect(block.querySelector("[data-widget-refused]"), `${id} answers`).toBeNull();
      expect(block.textContent).toContain(row);

      const chip = chipIn(block);
      expect(chip, `${id} answers, so its own head carries the word`).not.toBeNull();
      expect(chip?.getAttribute("data-scope-chip")).toBe("cashflow");
      // THE READING hover-only would break: the name is in the DOM text, the definition the extra.
      expect((chip?.textContent ?? "").trim()).toBe(en.reports.builderUi.scope.cashflow);
      expect(chip?.getAttribute("title")).toBe(en.reports.builderUi.scopeDetail.cashflow);
      // ONE word per block, not one per span the head happens to hold.
      expect(block.querySelectorAll("[data-scope-chip]")).toHaveLength(1);
      /* AND AFTER THE TITLE: the finisher's contents page reads `h4 > span:first-child` for the
         block's name — measured 13 September, four entries that all read the chip's word. */
      expect(block.querySelector("h4 > span:first-child")?.textContent?.trim()).toBe(title);
    }
    view.unmount();
  });

  it("says a figure that reads no transactions is one — never that it is unrestricted", () => {
    const view = renderWithI18n(<ReportTemplatePrint payload={payload(answers())} />);
    const block = blockOf(printRoot(), "w3");
    const chip = chipIn(block);
    expect(chip, "null is a claim, and the claim is printed").not.toBeNull();
    expect(chip?.getAttribute("data-scope-chip")).toBe("none");
    const text = (chip?.textContent ?? "").trim();
    expect(text).toBe(en.reports.builderUi.scope.none);
    /* The sentence a reader must never be able to take from it. */
    expect(text.toLowerCase()).not.toMatch(/\ball\b|\bevery\b/);
    expect(chip?.getAttribute("title")).toBe(en.reports.builderUi.scopeDetail.none);
    view.unmount();
  });

  it("carries no word on a block whose rows answer another question — the negative control", () => {
    const stale = answers(["expense"]);
    /* THE FIXTURE GUARD: stale for the reason intended, while its neighbours still answer. */
    expect(widgetAnswerState(CONFIG.widgets[0]!, stale[0], PERIOD)).toBe("stale");
    expect(widgetAnswerState(CONFIG.widgets[1]!, stale[1], PERIOD)).toBe("answers");

    const view = renderWithI18n(<ReportTemplatePrint payload={payload(stale)} />);
    const root = printRoot();
    const block = blockOf(root, "w1");
    expect(block.querySelector('[data-widget-refused="question-changed"]')).not.toBeNull();
    expect(
      block.querySelector("[data-scope-chip]"),
      "an answer to yesterday's question carries no claim about today's rows",
    ).toBeNull();
    /* So the line above is about staleness, not about a page that stopped drawing chips. */
    expect(chipIn(blockOf(root, "w2"))?.getAttribute("data-scope-chip")).toBe("cashflow");
    expect(chipIn(blockOf(root, "w3"))?.getAttribute("data-scope-chip")).toBe("none");
    view.unmount();
  });
});

describe("the word on the mailed page names what its window left out (her answer of 24 September)", () => {
  it("carries the words the block's own answer gives, and none where it gives none", () => {
    const [w1, ...rest] = answers();
    const resolved = [
      {
        ...w1!,
        question: { ...w1!.question!, left_out: { categories: true, single_bookings: true } },
      },
      ...rest,
    ];
    const view = renderWithI18n(<ReportTemplatePrint payload={payload(resolved)} />);
    const root = printRoot();
    expect((chipIn(blockOf(root, "w1"))?.textContent ?? "").trim()).toBe(
      `${en.reports.builderUi.scope.cashflow}\u00a0· ${en.reports.builderUi.scopeLeftOut.both}`,
    );
    expect((chipIn(blockOf(root, "w2"))?.textContent ?? "").trim()).toBe(
      en.reports.builderUi.scope.cashflow,
    );
    view.unmount();
  });
});
