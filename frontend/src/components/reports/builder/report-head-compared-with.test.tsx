/**
 * HER LINE, WHOLE: `Periode 1 – 29 augustus 2026 · vergeleken met juli 2026 · Bron: lokaal,
 * bijgewerkt 27 aug 14:12` — four segments in both her sheet drawings (`sjabloon winst en
 * verlies`, `gedeeld rapport`). Ours printed three; the compared window was nowhere on the paper
 * (measured 13 September, drawings row 257).
 *
 * The window is the planner's `previous_period`: for a whole calendar month, the whole calendar
 * month before it (the owner, 9 November 2026, #2752); for any other period, a month so far
 * included, the same days a month earlier, a day the month before lacks taking its last day
 * (#2766); a period over a month's end moves back by the fewest whole months that end it before
 * the period starts, so a pay period reads against the one before, a quarter against the quarter
 * before and a year against the year before. The head names both ranges: the
 * period, then the window it was compared with.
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

const CONFIG = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "kpi",
      datasource: { key: "cashflow_by_category", dimensions: ["category"], metrics: ["net"] },
      style: { title: "Block 1" },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER = [
  {
    widget_id: "w1",
    question: {
      datasource: "cashflow_by_category",
      from_date: "2026-08-01",
      to_date: "2026-08-31",
    },
    dataset: [{ category: "Groceries", net: -120 }],
  },
] as unknown as ReportResolvedWidget[];

function canvas(
  config: ReportTemplateConfig,
  period: { fromDate: string; toDate: string },
  ledgerStart?: string | null,
) {
  return renderWithI18n(
    <LayoutGridCanvas
      config={config}
      resolvedWidgets={ANSWER}
      period={period}
      ledgerStart={ledgerStart}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

const headOf = (root: Element) => root.querySelector("[data-paper-page] header")?.textContent ?? "";

describe("the page-1 head and the compared window", () => {
  it("names the month the figures were compared against — a whole month as that month", () => {
    const { container, unmount } = canvas(CONFIG, { fromDate: "2026-08-01", toDate: "2026-08-31" });
    expect(headOf(container)).toMatch(/compared with July 2026/);
    unmount();
  });

  it.each([
    [
      "1 – 7 August against 1 – 7 July",
      "2026-08-01",
      "2026-08-07",
      /Period 1\s*–\s*7 August 2026 · compared with 1\s*–\s*7 July 2026/,
    ],
    [
      "a month so far against the same days",
      "2026-08-01",
      "2026-08-29",
      /Period 1\s*–\s*29 August 2026 · compared with 1\s*–\s*29 July 2026/,
    ],
    [
      "29 – 31 March against February's last day",
      "2026-03-29",
      "2026-03-31",
      /compared with 28 February 2026(?!\s*–)/,
    ],
    [
      "the turn of the year",
      "2027-01-01",
      "2027-01-07",
      /Period 1\s*–\s*7 January 2027 · compared with 1\s*–\s*7 December 2026/,
    ],
    [
      "a pay period against the one before",
      "2026-10-25",
      "2026-11-24",
      /Period 25 October\s*–\s*24 November 2026 · compared with 25 September\s*–\s*24 October 2026/,
    ],
    [
      "a range across the turn of the year",
      "2026-12-28",
      "2027-01-07",
      /compared with 28 November\s*–\s*7 December 2026/,
    ],
    [
      "a partial span over three months, three back",
      "2026-07-15",
      "2026-09-15",
      /compared with 15 April\s*–\s*15 June 2026/,
    ],
    [
      "a quarter against the quarter before",
      "2026-07-01",
      "2026-09-30",
      /Period 1 July\s*–\s*30 September 2026 · compared with 1 April\s*–\s*30 June 2026/,
    ],
    [
      "a year against the year before",
      "2026-01-01",
      "2026-12-31",
      /compared with 1 January\s*–\s*31 December 2025/,
    ],
  ])("names the window it was compared with: %s (#2766)", (_case, fromDate, toDate, line) => {
    const { container, unmount } = canvas(CONFIG, { fromDate, toDate });
    expect(headOf(container)).toMatch(line);
    unmount();
  });

  it.each([
    [
      "January against December, over the turn of the year",
      "2027-01-01",
      "2027-01-31",
      "December 2026",
    ],
    ["March against February", "2026-03-01", "2026-03-31", "February 2026"],
    ["a 31-day month against a 30-day month", "2026-10-01", "2026-10-31", "September 2026"],
    ["a 30-day month against a 31-day month", "2026-06-01", "2026-06-30", "May 2026"],
  ])("names the previous calendar month: %s (#2752)", (_case, fromDate, toDate, previous) => {
    const { container, unmount } = canvas(CONFIG, { fromDate, toDate });
    expect(headOf(container)).toMatch(new RegExp(`compared with ${previous}`));
    unmount();
  });

  it("names the same days for a period in the middle of a month", () => {
    const { container, unmount } = canvas(CONFIG, { fromDate: "2026-08-10", toDate: "2026-08-20" });
    // The planner's `_comparison_window`: 10 – 20 July, no longer the eleven days before 10 August.
    expect(headOf(container)).toMatch(/compared with 10\s*–\s*20 July 2026/);
    unmount();
  });

  it("names no window that starts before the ledger's first booking (#1538)", () => {
    // Day one: the ledger begins on 23 September, so August holds nothing to compare with.
    const { container, unmount } = canvas(
      CONFIG,
      { fromDate: "2026-09-01", toDate: "2026-09-25" },
      "2026-09-23",
    );
    expect(headOf(container), "the head is drawn").toContain("Period");
    expect(headOf(container)).not.toMatch(/compared with/);
    unmount();
  });

  it("names none without a ledger, and still names one the ledger covers", () => {
    const empty = canvas(CONFIG, { fromDate: "2026-09-01", toDate: "2026-09-25" }, null);
    expect(headOf(empty.container), "the head is drawn").toContain("Period");
    expect(headOf(empty.container)).not.toMatch(/compared with/);
    empty.unmount();
    const covered = canvas(CONFIG, { fromDate: "2026-08-01", toDate: "2026-08-31" }, "2026-07-01");
    expect(headOf(covered.container)).toMatch(/compared with July 2026/);
    covered.unmount();
  });

  it("says nothing about it when the report's switch is off", () => {
    const { container, unmount } = canvas(
      { ...CONFIG, compare: false },
      { fromDate: "2026-08-01", toDate: "2026-08-31" },
    );
    expect(headOf(container)).not.toMatch(/compared with/);
    unmount();
  });
});
