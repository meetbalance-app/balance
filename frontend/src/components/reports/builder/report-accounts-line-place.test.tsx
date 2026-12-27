/**
 * The accounts line stands in exactly one place — never nowhere, never twice.
 *
 * HER RULING, 4 September 2026 (`ANTWOORD-spec-is-de-bron-4-september.md` §2, and the same
 * sentence in `ANTWOORD-voorblad.md`): "Met voorblad: op het voorblad. Zonder voorblad: in de
 * rapportkop van pagina 1. Nooit nergens, en nooit op beide." The line is the report's own scope —
 * which accounts every figure was counted over — so it belongs on the topmost surface that speaks
 * for all the figures: the cover when there is one, the page-1 head when there is not.
 *
 * WHY IT IS TESTED AS AN EXCLUSIVE PAIR rather than as two separate assertions. Between
 * 2 September and this ruling the line lived in the head unconditionally, and the cover carried a
 * comment where it used to be. A test that only asserted "the cover has it" would have passed on a
 * document that printed it twice — the failure the ruling names first. So each case asserts both
 * halves: where it is, and where it is not.
 *
 * WHAT THIS DOES NOT COVER: the refusal itself. Whether a report HAS one shared scope is
 * `coveredAccounts`, tested beside this file in `cover-scope.test.ts` on all four of its refusals.
 * Here every widget deliberately carries the same scope, so the line exists and the only question
 * is which sheet draws it.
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

/** One block per sheet, so `pages` follows the page assignment rather than a table's length. */
function configOf(pages: number): ReportTemplateConfig {
  return {
    /* `pages` IS THE ASSIGNMENT ITSELF (`pagesOf`: an explicit list wins over paginating the
       layout), so one block per sheet is one id per entry. */
    pages: Array.from({ length: pages }, (_, i) => [`w${i + 1}`]),
    layout: Array.from({ length: pages }, (_, i) => ({
      widgetId: `w${i + 1}`,
      x: 0,
      y: i * 4,
      w: 12,
      h: 4,
    })),
    widgets: Array.from({ length: pages }, (_, i) => ({
      id: `w${i + 1}`,
      type: "kpi",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["net"],
        filters: {},
      },
      style: { title: `Block ${i + 1}` },
    })),
  } as unknown as ReportTemplateConfig;
}

/** The same scope on every block — the one case in which the line exists at all. */
function answersFor(config: ReportTemplateConfig): ReportResolvedWidget[] {
  return config.widgets.map(
    (widget) =>
      ({
        widget_id: widget.id,
        question: {
          datasource: "cashflow_by_category",
          from_date: PERIOD.fromDate,
          to_date: PERIOD.toDate,
          scope: {
            name: "cashflow",
            restricts_accounts: true,
            account_names: ["Betaalrekening", "Spaarrekening"],
          },
        },
        dataset: [{ category: "Groceries", net: -120 }],
      }) as unknown as ReportResolvedWidget,
  );
}

function canvas(pages: number, cover?: boolean) {
  const config = configOf(pages);
  return renderWithI18n(
    <LayoutGridCanvas
      config={config}
      resolvedWidgets={answersFor(config)}
      period={PERIOD}
      cover={cover}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

const accountsIn = (root: Element, selector: string) =>
  root.querySelectorAll(`${selector} [data-paper-accounts]`).length;

describe("the accounts line stands in one place", () => {
  it("goes on the cover, and the head then says nothing", () => {
    const { container, unmount } = canvas(3);
    expect(
      container.querySelector("[data-paper-cover]"),
      "three sheets draw a cover",
    ).not.toBeNull();
    expect(accountsIn(container, "[data-paper-cover]"), "the cover carries the line").toBe(1);
    expect(accountsIn(container, "[data-paper-page]"), "and the page-1 head does not").toBe(0);
    unmount();
  });

  it("stays in the page-1 head when there is no cover", () => {
    const { container, unmount } = canvas(2);
    expect(container.querySelector("[data-paper-cover]"), "two sheets draw none").toBeNull();
    expect(accountsIn(container, "[data-paper-page]"), "the head carries the line").toBe(1);
    unmount();
  });

  it("follows the reader's own cover switch, not just the page count", () => {
    /* The threshold is a default, not the rule: `cover` is her on/off, and the line follows the
       sheet that exists rather than the number of sheets. Both directions, because a rule tested
       in one direction only is a rule tested on its easy half. */
    const on = canvas(2, true);
    expect(accountsIn(on.container, "[data-paper-cover]")).toBe(1);
    expect(accountsIn(on.container, "[data-paper-page]")).toBe(0);
    on.unmount();

    const off = canvas(3, false);
    expect(off.container.querySelector("[data-paper-cover]")).toBeNull();
    expect(accountsIn(off.container, "[data-paper-page]")).toBe(1);
    off.unmount();
  });

  it("never draws it twice, whatever the composition", () => {
    for (const [pages, cover] of [
      [2, undefined],
      [3, undefined],
      [2, true],
      [3, false],
      [5, undefined],
    ] as const) {
      const { container, unmount } = canvas(pages, cover);
      expect(
        container.querySelectorAll("[data-paper-accounts]").length,
        `${pages} sheet(s), cover ${String(cover)}: the line exists exactly once`,
      ).toBe(1);
      unmount();
    }
  });
});
