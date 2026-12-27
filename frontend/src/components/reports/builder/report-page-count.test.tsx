import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { LayoutGridCanvas } from "./layout-grid-canvas";

/**
 * THE PAGE COUNT IS TWO NUMBERS — her ruling of 3 September (`ANTWOORD-eigen-pakket-3-september.md`
 * §A5), and they must be told apart:
 *
 *   composed   the sheets the reader set down          -> the cover threshold of three, the readout
 *   printed    those plus the continuation sheets a     -> the footer's `n / m`, the caption under
 *              table produces, plus the appendix           each sheet, the PDF
 *
 * Measured before the repair: one composed page carrying a table of 120 rows printed on three
 * sheets, and the cover appeared BY ITSELF, because the threshold read the printed stack. "Het
 * voorblad verschijnt niet vanzelf omdat augustus meer rijen had dan juli — de drempel telt wat jij
 * componeerde."
 */
beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

/** ONE composed page: a single table slot, two rows tall in the grid. */
const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 2 }],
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

/** …answered with 120 rows, which no sheet holds: the table continues onto more sheets. */
const ANSWER = {
  widget_id: "w1",
  widget_type: "table",
  datasource_key: "transactions_by_category",
  total_rows: 120,
  question: {
    datasource_key: "transactions_by_category",
    dimensions: ["category"],
    metrics: ["amount"],
    filters: {},
    from_date: PERIOD.fromDate,
    to_date: PERIOD.toDate,
  },
  dataset: Array.from({ length: 120 }, (_, i) => ({ category: `Row ${i + 1}`, amount: 10 + i })),
} as unknown as ReportResolvedWidget;

function canvas() {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={[ANSWER]}
      period={PERIOD}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

describe("composed pages against printed sheets (§A5)", () => {
  it("prints the one composed page on several sheets", () => {
    const { container, unmount } = canvas();
    /* THE INSTRUMENT: without a stack taller than the composition, the two assertions below would
       pass on a report where composed and printed are the same number, and prove nothing. */
    expect(container.querySelectorAll("[data-paper-page]").length).toBeGreaterThanOrEqual(3);
    unmount();
  });

  it("does not summon a cover for sheets a table produced", () => {
    const { container, unmount } = canvas();
    expect(container.querySelector("[data-paper-cover]")).toBeNull();
    unmount();
  });

  it("reads out the composed page of the composed count beside the zoom", () => {
    const { container, unmount } = canvas();
    const readout = [...container.querySelectorAll("span")].find((span) =>
      /^Page \d+ of \d+$/.test(span.textContent?.trim() ?? ""),
    );
    expect(readout, "the readout beside the zoom").toBeDefined();
    expect(readout?.textContent?.trim()).toBe("Page 1 of 1");
    /* AND THE CAPTION UNDER THE SHEET KEEPS THE PHYSICAL COUNT: which sheet you are holding is the
       question a reader arranging sheets has, and it is the number the footer prints. */
    const caption = container.querySelector("[data-sheet-caption]");
    expect(caption?.textContent).toMatch(/Page 1 of [3-9]/);
    unmount();
  });
});

describe("her §5 continuation names its pages (b4 of `het vel op de pers`)", () => {
  /* "Onderaan het afgebroken deel rechts: Wordt vervolgd op pagina n" and, on the next sheet,
     the title with "vervolg van pagina n" muted. Measured 14 September (status slices 3, 7, 8):
     the only continuation word was "(vervolg)", with no page on either side. */
  it("says on which page a broken table goes on, and from which page a continuation comes", () => {
    const { container, unmount } = canvas();
    const sheets = [...container.querySelectorAll("[data-paper-page]")];
    expect(sheets.length).toBeGreaterThanOrEqual(3);
    const first = sheets[0]!;
    const second = sheets[1]!;
    const last = sheets[sheets.length - 1]!;
    const goesOn = first.querySelector("[data-block-continues-on]");
    expect(goesOn?.textContent?.trim()).toBe("Continued on page 2");
    const comesFrom = second.querySelector("[data-block-continued]");
    expect(comesFrom?.textContent?.trim()).toBe("continued from page 1");
    // The closing window comes from somewhere and goes nowhere.
    expect(last.querySelector("[data-block-continued]")).not.toBeNull();
    expect(last.querySelector("[data-block-continues-on]")).toBeNull();
    unmount();
  });

  /* THE APPENDIX SHEETS ARE THE SAME PAPER. A chart's rows go to the data appendix, and a long
     one runs over several appendix sheets through the same paginator — which keeps room for the
     line — but the entry said only "(continued)" and never where (the second readers of
     14 September). The printed numbers continue past the content sheets. */
  it("names the pages on the appendix sheets too", () => {
    const chart: ReportTemplateConfig = {
      layout: [{ widgetId: "c1", x: 0, y: 0, w: 12, h: 2 }],
      widgets: [
        {
          id: "c1",
          type: "bar",
          datasource: {
            key: "transactions_by_category",
            dimensions: ["category"],
            metrics: ["amount"],
          },
          style: { title: "Where it went, drawn" },
        },
      ],
    } as unknown as ReportTemplateConfig;
    const answer = {
      ...ANSWER,
      widget_id: "c1",
      widget_type: "bar",
    } as unknown as ReportResolvedWidget;
    const { container, unmount } = renderWithI18n(
      <LayoutGridCanvas
        config={chart}
        resolvedWidgets={[answer]}
        period={PERIOD}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    const entries = [...container.querySelectorAll("[data-appendix-entry]")];
    expect(
      entries.length,
      "the instrument: the chart's rows run over several appendix sheets",
    ).toBeGreaterThanOrEqual(3);
    const first = entries[0]!;
    const second = entries[1]!;
    const last = entries[entries.length - 1]!;
    // The content sheet is page 1; the appendix starts on page 2.
    expect(first.querySelector("[data-block-continues-on]")?.textContent?.trim()).toBe(
      "Continued on page 3",
    );
    expect(second.querySelector("[data-block-continued]")?.textContent?.trim()).toBe(
      "continued from page 2",
    );
    expect(last.querySelector("[data-block-continued]")).not.toBeNull();
    expect(last.querySelector("[data-block-continues-on]")).toBeNull();
    unmount();
  });
});
