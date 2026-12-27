/**
 * A block says what it counted, on the block (#688, her choice 1f).
 *
 * THE DEFECT IT ANSWERS. Two blocks that look identical can count different rows, and no screen
 * said so. A credit-card repayment was counted as income for eight months because the builder and
 * the dashboard held different definitions of the same word (#642, #670). The planner has stamped
 * every resolved widget with a named scope since then — and until now nothing read it: the type was
 * not even exported, and a grep for a reader outside `types.ts` found none.
 *
 * TWO OF HER RULINGS ARE PINNED HERE, and they are the two that would quietly rot:
 *   · the name is in the TEXT, not only in a tooltip. "Hover-only verdwijnt precies voor wie alleen
 *     meekijkt — dat is hoe de creditcard-aflossing acht maanden onopgemerkt bleef."
 *   · `scope === null` reads as "not a transaction figure", NEVER as an absence of restriction.
 *     Three datasources read no transaction at all, and a reader who takes an unlabelled block for
 *     an unrestricted one has been told the opposite of the truth.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { LayoutGridCanvas } from "./layout-grid-canvas";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 5 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "transactions_by_category",
        dimensions: ["category"],
        metrics: ["amount"],
      },
      style: { title: "Where it went" },
    },
  ],
} as unknown as ReportTemplateConfig;

function answer(scope: unknown, leftOut: unknown = null): ReportResolvedWidget {
  return {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "transactions_by_category",
    total_rows: 2,
    question: {
      datasource_key: "transactions_by_category",
      dimensions: ["category"],
      metrics: ["amount"],
      filters: {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
      scope,
      left_out: leftOut,
    },
    dataset: [{ category: "Groceries", amount: 100 }],
  } as unknown as ReportResolvedWidget;
}

const CASHFLOW = {
  name: "cashflow",
  excludes_internal_transfers: true,
  excludes_duplicates: true,
  excludes_own_counterparties: true,
  excludes_cashflow_excluded_categories: true,
  restricts_accounts: true,
};

function canvas(resolved: ReportResolvedWidget[]) {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={resolved}
      period={PERIOD}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

const chip = () => document.querySelector("[data-scope-chip]");

describe("the chip names what the block counted", () => {
  it("shows the scope's name in the text, not only in a tooltip", () => {
    const { unmount } = canvas([answer(CASHFLOW)]);
    const el = chip();
    expect(el, "a resolved block must carry a scope chip").not.toBeNull();
    expect(el?.getAttribute("data-scope-chip")).toBe("cashflow");
    // THE READING that hover-only would break: the name is in the DOM text.
    expect((el?.textContent ?? "").trim()).toBe(en.reports.builderUi.scope.cashflow);
    // and the longer definition is the extra, not the channel
    expect(el?.getAttribute("title")).toBe(en.reports.builderUi.scopeDetail.cashflow);
    unmount();
  });

  it.each(["cashflow", "spend", "activity"])("distinguishes %s from the others", (name) => {
    const { unmount } = canvas([answer({ ...CASHFLOW, name })]);
    expect(chip()?.getAttribute("data-scope-chip")).toBe(name);
    unmount();
  });
});

describe("the stamp names what its window left out (her answer of 24 September)", () => {
  const label = en.reports.builderUi.scope.cashflow;
  it.each([
    [{ categories: true, single_bookings: false }, en.reports.builderUi.scopeLeftOut.categories],
    [
      { categories: false, single_bookings: true },
      en.reports.builderUi.scopeLeftOut.singleBookings,
    ],
    [{ categories: true, single_bookings: true }, en.reports.builderUi.scopeLeftOut.both],
  ])("%o reads as the scope and its words", (leftOut, words) => {
    const { unmount } = canvas([answer(CASHFLOW, leftOut)]);
    expect((chip()?.textContent ?? "").trim()).toBe(`${label}\u00a0· ${words}`);
    unmount();
  });

  it("names nothing when nothing in its window was left out", () => {
    const { unmount } = canvas([answer(CASHFLOW, { categories: false, single_bookings: false })]);
    expect((chip()?.textContent ?? "").trim()).toBe(label);
    unmount();
  });
});

describe("no scope is not the same as no restriction", () => {
  it("says a null scope is not a transaction figure", () => {
    const { unmount } = canvas([answer(null)]);
    const text = (chip()?.textContent ?? "").trim();
    expect(text).toBe(en.reports.builderUi.scope.none);
    // The sentence a reader must never be able to take from it.
    expect(text.toLowerCase()).not.toContain("all");
    expect(chip()?.getAttribute("title")).toContain("does not mean every account is included");
    unmount();
  });

  it("says so for a scope name it does not recognise, rather than dropping the chip", () => {
    const { unmount } = canvas([answer({ ...CASHFLOW, name: "something_new" })]);
    expect(chip()?.getAttribute("data-scope-chip")).toBe("unknown");
    expect((chip()?.textContent ?? "").trim()).toBe(en.reports.builderUi.scope.unknown);
    unmount();
  });
});

describe("a block with no answer claims no scope", () => {
  it("carries no chip at all", () => {
    const { unmount } = canvas([]);
    expect(chip(), "an unresolved block must not claim to have counted anything").toBeNull();
    unmount();
  });
});

/* ── A stale answer is not an answer ────────────────────────────────────────────────────────────
 *
 * The gap an invariant sweep of this surface found: the test above
 * renders an EMPTY `resolvedWidgets` array, so it passes just as well against `resolved ? chip :
 * null`. Nothing rendered an answer that is PRESENT but answers a different question — which is
 * the case the code is actually written for (`layout-grid-canvas.tsx`: `=== "answers"`,
 * deliberately not `!== "stale"`).
 *
 * Why it matters: the chip says which rows THESE figures counted. Once the settings have moved on,
 * the figures on screen are last question's figures, and a label naming this question's scope over
 * them is the one thing worse than no label. */
describe("a chip may not describe figures that answer a different question", () => {
  it("is gone once the block's settings have moved past its answer", () => {
    const stale = answer(CASHFLOW);
    /* The block now asks for a different metric; the dataset on screen is the old one. */
    const moved = {
      ...CONFIG,
      widgets: [
        {
          ...CONFIG.widgets[0]!,
          datasource: {
            ...CONFIG.widgets[0]!.datasource,
            metrics: ["transaction_count"],
          },
        },
      ],
    } as unknown as ReportTemplateConfig;

    const view = renderWithI18n(
      <LayoutGridCanvas
        config={moved}
        resolvedWidgets={[stale]}
        period={PERIOD}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );

    expect(
      chip(),
      "an answer to yesterday's question carries no claim about today's rows",
    ).toBeNull();
    view.unmount();
  });

  it("is there when the answer still answers, so the assertion above is about staleness", () => {
    /* The inversion, stated: without this the test above would pass against a canvas that never
       draws a chip at all. */
    const view = canvas([answer(CASHFLOW)]);
    expect(chip(), "the same fixture, un-moved, still carries its chip").not.toBeNull();
    expect(chip()?.textContent ?? "", "and it names the scope in its text").toContain(
      en.reports.builderUi.scope.cashflow,
    );
    view.unmount();
  });
});
