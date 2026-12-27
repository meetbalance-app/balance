/**
 * A block that covers a different window says so — on the sheet, and in the panel.
 *
 * HER RULING (`besluiten/ANTWOORD-blok-eigen-periode.md`): "Wijkt de periode af, dan staat die
 * naast de blokkop, gedempt, op dezelfde regel als de titel … Op papier zichtbaar, ook in
 * zwart-wit. Geen kleur, geen pictogram: gewoon de periode uitgeschreven."
 *
 * THE HALF THAT WAS MISSING. The canvas grew this line on 31 August; the SHEET did not, and the
 * sheet is the surface her sentence is about — the head that promises one month is the printed one.
 * A reader of the PDF had no way at all to know the net-worth line covered two years.
 *
 * The panel's half is the second state of her last field: "Volgt het rapport" / "Eigen periode",
 * with the window written out under whichever holds.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";
import { WidgetPropertiesPanel } from "./widget-properties-panel";
import { ownWindowOf } from "./block-span";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const CONFIG: ReportTemplateConfig = {
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "w2", x: 0, y: 4, w: 12, h: 4 },
  ],
  widgets: [
    {
      id: "w1",
      type: "line",
      datasource: {
        key: "net_worth_history",
        dimensions: ["month"],
        metrics: ["net_worth"],
        filters: {},
      },
      style: { title: "Net worth" },
    },
    {
      id: "w2",
      type: "bar",
      datasource: {
        key: "income_vs_expense_trend",
        dimensions: ["month"],
        metrics: ["income", "expense"],
        filters: {},
      },
      style: { title: "Income and expense" },
    },
  ],
};

/** The report asks for August; the level was resolved over two years, the flow over August. */
const RESOLVED: ReportResolvedWidget[] = [
  {
    widget_id: "w1",
    widget_type: "line",
    datasource_key: "net_worth_history",
    question: {
      datasource_key: "net_worth_history",
      dimensions: ["month"],
      metrics: ["net_worth"],
      filters: {},
      from_date: "2026-08-01",
      to_date: "2026-08-29",
      read_from_date: "2024-09-01",
      read_to_date: "2026-08-29",
    },
    dataset: [
      { month: "2024-09", net_worth: 240000 },
      { month: "2025-08", net_worth: 268000 },
      { month: "2026-08", net_worth: 289764.93 },
    ],
  },
  {
    widget_id: "w2",
    widget_type: "bar",
    datasource_key: "income_vs_expense_trend",
    question: {
      datasource_key: "income_vs_expense_trend",
      dimensions: ["month"],
      metrics: ["income", "expense"],
      filters: {},
      from_date: "2026-08-01",
      to_date: "2026-08-29",
    },
    dataset: [{ month: "2026-08", income: 4520.43, expense: 3357.09 }],
  },
];

function printSheet() {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={RESOLVED}
      templateName="Household cashflow"
      templateDescription="August"
      fromDate="2026-08-01"
      toDate="2026-08-29"
      generatedAt="2026-09-01T08:00:00"
    />,
  );
}

describe("a block's own window, on paper", () => {
  it("prints the span beside the title of the block that deviates", () => {
    const { container } = printSheet();
    const level = container.querySelector('[data-widget-id="w1"] [data-block-span]');
    expect(level?.textContent).toBe("Sept 2024 – Aug 2026");
  });

  it("says nothing on the block that follows the report", () => {
    /* Her rule's other half, and the one that keeps the first readable: "Een blok volgt standaard
       de periode van het rapport. Dan zegt het blok er niets over — de kop van pagina 1 heeft het
       al gezegd." A span on every block is a span on none. */
    const { container } = printSheet();
    expect(container.querySelector('[data-widget-id="w2"] [data-block-span]')).toBeNull();
  });

  it("carries no colour and no icon — just the period written out", () => {
    /* What the designer asked of the period on the sheet, as built on 2 September 2026 (#772):
       "Op papier zichtbaar, ook in zwart-wit. Geen kleur, geen pictogram." */
    const { container } = printSheet();
    const span = container.querySelector('[data-widget-id="w1"] [data-block-span]');
    expect(span?.className).toContain("text-text-muted");
    expect(span?.className).not.toMatch(/text-(income|expense|danger|warn)/);
    expect(span?.querySelector("svg")).toBeNull();
  });

  it("stands on the title's own line", () => {
    const { container } = printSheet();
    const span = container.querySelector('[data-widget-id="w1"] [data-block-span]');
    expect(span?.parentElement?.tagName).toBe("H4");
  });
});

describe("the inspector's last field", () => {
  it("reads the declared window rather than measuring the rows", () => {
    expect(ownWindowOf(RESOLVED[0])).toEqual({ fromDate: "2024-09-01", toDate: "2026-08-29" });
    expect(ownWindowOf(RESOLVED[1])).toBeNull();
    expect(ownWindowOf(undefined)).toBeNull();
  });

  it("names the second state and writes the window under it", () => {
    const { container, getByText } = renderWithI18n(
      <WidgetPropertiesPanel
        widget={CONFIG.widgets[0] ?? null}
        onChange={() => {}}
        ownWindow={{ fromDate: "2024-09-01", toDate: "2026-08-29" }}
      />,
    );
    expect(container.querySelector('[data-block-period="own"]')).not.toBeNull();
    expect(getByText("Sept 2024 – Aug 2026")).toBeTruthy();
  });

  it("keeps the first state for a block that follows the report", () => {
    const { container } = renderWithI18n(
      <WidgetPropertiesPanel widget={CONFIG.widgets[1] ?? null} onChange={() => {}} />,
    );
    expect(container.querySelector('[data-block-period="follows"]')).not.toBeNull();
    expect(container.querySelector("[data-block-period-window]")).toBeNull();
  });
});

describe("her third state: the period reaches back past the data (§26.3)", () => {
  /* "Reikt de periode verder terug dan de gegevens, dan staat onder de blokkop `Gegevens vanaf
      4 maart 2024 · de periode begint eerder`."
   *
   * THIS IS WHAT A WIDENED WINDOW OWES ITS READER. A stock series now reads two years so it stops
   * being one dot; on a household that has been syncing for six months, that same line is six
   * months long and the head above it says two years. The planner measures the source's first
   * datum — never the dataset's first row, because a quiet January is not the start of a
   * household — and stamps it only when the window reaches past it. */
  const stamped: ReportResolvedWidget = {
    ...RESOLVED[0]!,
    question: { ...RESOLVED[0]!.question!, data_from: "2025-03-04" },
  };

  it("says nothing on a block whose source can answer the whole period", () => {
    const { container } = printSheet();
    expect(container.querySelector("[data-data-from]")).toBeNull();
  });

  it("names the day the data begins, with its year", () => {
    const { container } = renderWithI18n(
      <ReportPrintDocument
        config={CONFIG}
        resolvedWidgets={[stamped, RESOLVED[1]!]}
        templateName="Household cashflow"
        templateDescription="August"
        fromDate="2026-08-01"
        toDate="2026-08-29"
        generatedAt="2026-09-01T08:00:00"
      />,
    );
    const line = container.querySelector('[data-widget-id="w1"] [data-data-from]');
    expect(line?.textContent).toContain("2025");
    expect(line?.textContent).toContain("March");
    // The year is never dropped: this sentence only ever appears on a block whose window reaches
    // into another one, which is exactly where a bare "4 March" would be ambiguous.
    expect(container.querySelectorAll("[data-data-from]")).toHaveLength(1);
  });
});
