/**
 * THE APPENDIX PRINTS THE COLUMNS THAT WERE ASKED FOR (#1782).
 *
 * A statement asks for its `line` and for `amount`, `previous` and `delta_pct`, and its rows carry
 * more than that: `group`, `kind` and `signed` tell the statement block how to draw a line, and
 * `delta` rides beside the percentage. The statement's `line` is not a key of its rows — the planner
 * writes the line's name as `label` — so the appendix found none of the asked dimensions, fell back
 * to every key of the first row, and printed `Group · Kind · Label · Delta · Signed · Amount`, with
 * cells like `income · line · … · false`, while the asked `previous` and `delta_pct` fell off at its
 * six columns. Measured in the build run of 28 September 2026 (#1683, #1719).
 */
import { waitFor } from "@testing-library/react";
import { beforeAll, describe, expect, it } from "vitest";

import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";
import nl from "@/lib/i18n/messages/nl.json";
import { renderWithI18n } from "@/test/render";

import { ReportPrintDocument } from "./report-print-document";

const B = nl.reports.builderUi;
const PERIOD = { from_date: "2026-08-01", to_date: "2026-08-31" };

const STATEMENT: ReportTemplateWidget = {
  id: "s1",
  type: "statement",
  datasource: {
    key: "profit_loss",
    dimensions: ["line"],
    metrics: ["amount", "previous", "delta_pct"],
    filters: {},
  },
  style: { title: "" },
} as unknown as ReportTemplateWidget;

const ROWS = [
  {
    group: "income",
    kind: "line",
    label: "Salary",
    amount: 3200,
    previous: 3000,
    delta: 200,
    delta_pct: 6.7,
    signed: false,
  },
  {
    group: "income",
    kind: "total",
    label: "Total income",
    amount: 3200,
    previous: 3000,
    delta: 200,
    delta_pct: 6.7,
    signed: false,
  },
  {
    group: "result",
    kind: "total",
    label: "Net result",
    amount: 900,
    previous: 750,
    delta: 150,
    delta_pct: 20,
    signed: true,
  },
];

function answer(): ReportResolvedWidget {
  return {
    widget_id: STATEMENT.id,
    widget_type: STATEMENT.type,
    datasource_key: "profit_loss",
    total_rows: ROWS.length,
    question: {
      ...PERIOD,
      datasource_key: "profit_loss",
      dimensions: ["line"],
      metrics: ["amount", "previous", "delta_pct"],
      filters: {},
    },
    dataset: ROWS,
  } as unknown as ReportResolvedWidget;
}

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

describe("the data appendix of a statement", () => {
  it("prints the line and the three asked metrics, and none of the rows' internal columns", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    const { container } = renderWithI18n(
      <ReportPrintDocument
        config={
          {
            layout: [{ widgetId: "s1", x: 0, y: 0, w: 12, h: 5 }],
            widgets: [STATEMENT],
          } as unknown as ReportTemplateConfig
        }
        resolvedWidgets={[answer()]}
        templateName="Winst en verlies"
        templateDescription=""
        fromDate={PERIOD.from_date}
        toDate={PERIOD.to_date}
        generatedAt="2026-09-01T06:12:00"
      />,
    );
    const table = () => container.querySelector(".report-print-appendix-table");
    await waitFor(() =>
      expect(container.querySelector(".report-page-appendix")?.textContent).toContain(
        B.dataAppendixTitle,
      ),
    );
    const heads = Array.from(table()?.querySelectorAll("thead th") ?? [], (th) =>
      th.textContent?.trim(),
    );
    expect(heads).toEqual([
      B.fieldLabel.label,
      B.fieldLabel.amount,
      B.fieldLabel.previous,
      B.fieldLabel.delta_pct,
    ]);
    const firstRow = Array.from(table()?.querySelectorAll("tbody tr")[0]?.children ?? [], (td) =>
      td.textContent?.trim(),
    );
    expect(firstRow[0]).toBe("Salary");
    expect(firstRow).toHaveLength(4);
    const cells = table()?.querySelector("tbody")?.textContent ?? "";
    expect(cells).not.toMatch(/\b(income|result|line|total|false|true)\b/);
    // The planner's own line names read in the reader's language, as #1683 made them.
    expect(cells).toContain(B.serverLabel.total_income);
    expect(cells).toContain(B.serverLabel.net_result);
  });
});
