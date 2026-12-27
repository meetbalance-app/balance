import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import { formatEur } from "@/lib/utils";
import { NOT_MEASURED } from "@/lib/utils";
import type { ReportResolvedWidget, ReportTemplateConfig, ReportWidgetType } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";

// The two PDF paths (on-demand /render/report-pdf and headless /render/report-template) both
// scrape a fixed DOM contract out of ReportPrintDocument — see report-pdf-finish.ts. If any of
// these selectors / data-attributes are renamed or dropped, the cover, TOC and running footer
// silently break in BOTH PDFs. This test locks that contract.

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["income", "expense", "net"],
        filters: {},
      },
      style: { title: "Spend by category" },
    },
  ],
};

const RESOLVED: ReportResolvedWidget[] = [
  {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "cashflow_by_category",
    dataset: [{ category: "Groceries", income: 0, expense: -120, net: -120 }],
  },
];

function renderDoc() {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={RESOLVED}
      templateName="Board pack"
      templateDescription="A complete household story"
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
    />,
  );
}

describe("ReportPrintDocument PDF scrape contract", () => {
  it("exposes the print-target root with the metadata data-attributes", () => {
    renderDoc();
    const root = document.getElementById("report-builder-print-target");
    expect(root).not.toBeNull();
    expect(root?.getAttribute("data-report-template")).toBe("Board pack");
    expect(root?.getAttribute("data-report-from")).toBe("2026-01-01");
    expect(root?.getAttribute("data-report-to")).toBe("2026-01-31");
    expect(root?.getAttribute("data-report-generated-at")).toBe("2026-02-15T10:00:00");
  });

  it("emits localized cover/TOC chrome labels (derived from the app-wide page-of string)", () => {
    renderDoc();
    const root = document.getElementById("report-builder-print-target");
    // English source locale in tests: these are the exact words the finisher injects into the
    // cover, the TOC heading and the running footer ("Page" N / M).
    expect(root?.getAttribute("data-pdf-label-contents")).toBe("Contents");
    expect(root?.getAttribute("data-pdf-label-page")).toBe("Page");
    expect(root?.getAttribute("data-pdf-label-generated")).toBe("Generated");
  });

  it("keeps the cover + widget selectors the finisher reads", () => {
    const { container } = renderDoc();
    expect(container.querySelector(".report-cover-title")?.textContent).toContain("Board pack");
    /* THE VALUE, NOT THE LABEL. `.report-cover-period-label` was asserted here until 10 September
       2026, when the designer took the three cover labels off the sheet — the PDF prints none of
       them. What the finisher actually builds the cover from is this one, and `meta.periodLabel`
       was read into the metadata and used nowhere. */
    expect(container.querySelector(".report-cover-period")).not.toBeNull();
    expect(container.querySelector(".report-cover-period-label")).toBeNull();
    expect(container.querySelectorAll(".report-print-widget").length).toBeGreaterThan(0);
  });
});

// recharts' ResponsiveContainer needs ResizeObserver, which jsdom does not implement.
// Stubbed HERE rather than in the shared setup on purpose: `settings-page.tsx:248` and
// `accounts-bar.tsx:123` branch on `typeof ResizeObserver !== "undefined"`, so defining it
// globally would silently move their tests onto the observer path.
beforeAll(() => {
  if (typeof globalThis.ResizeObserver === "undefined") {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
});

// Every widget type, actually rendered. `metricColor` reads a sibling-metric array that
// each chart branch declares for itself; referencing the wrong one is invisible to tsc,
// because the reference sits inside a `.map()` callback and TypeScript exempts function
// bodies from its use-before-declaration check. At runtime it is a TDZ ReferenceError.
// Rendering each type is the only thing that catches that.
/* EVERY TYPE THAT READS DATA. `note` is deliberately absent and the type says so: it is the one
   block with no datasource at all (her section 22), so `defaultDatasourceFor` has nothing to hand
   back for it and a case here would be asserting that a question exists where there is none. The
   note has its own coverage in `report-note-block.test.tsx`. */
const ALL_WIDGET_TYPES: Exclude<ReportWidgetType, "note">[] = [
  "sankey",
  "bar",
  "stacked_bar",
  "line",
  "scatter",
  "radar",
  "pie",
  "area",
  "kpi",
  "custom_kpi",
  "table",
  "statement",
];

const CHART_DATASET = [
  { category: "Groceries", category_id: "cat_groceries", assets: 900, liabilities: 120, net: 780 },
  { category: "Transport", category_id: "cat_transport", assets: 400, liabilities: 60, net: 340 },
  { category: "Dining", category_id: "cat_dining", assets: 220, liabilities: 30, net: 190 },
];

describe.each(ALL_WIDGET_TYPES)("ReportPrintDocument renders a %s widget", (type) => {
  it("without throwing", () => {
    const config: ReportTemplateConfig = {
      layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
      widgets: [
        {
          id: "w1",
          type,
          datasource: {
            key: "cashflow_by_category",
            dimensions: ["category"],
            metrics: ["assets", "liabilities", "net"],
            filters: {},
          },
          style: { title: `A ${type} widget` },
        },
      ],
    };
    const resolved: ReportResolvedWidget[] = [
      {
        widget_id: "w1",
        widget_type: type,
        datasource_key: "cashflow_by_category",
        dataset: CHART_DATASET,
      },
    ];

    const { container } = renderWithI18n(
      <ReportPrintDocument
        config={config}
        resolvedWidgets={resolved}
        templateName="Board pack"
        templateDescription=""
        fromDate="2026-01-01"
        toDate="2026-01-31"
        generatedAt="2026-02-15T10:00:00"
      />,
    );
    expect(container.querySelectorAll(".report-print-widget").length).toBeGreaterThan(0);
  });
});

describe("ReportPrintDocument pie slices", () => {
  function renderPie(dataset: Record<string, unknown>[], style: Record<string, unknown> = {}) {
    const config: ReportTemplateConfig = {
      layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
      widgets: [
        {
          id: "w1",
          type: "pie",
          datasource: {
            key: "cashflow_by_category",
            dimensions: ["category"],
            metrics: ["amount"],
            filters: {},
          },
          style: { title: "Spend", ...style },
        },
      ],
    };
    return renderWithI18n(
      <ReportPrintDocument
        config={config}
        resolvedWidgets={[
          {
            widget_id: "w1",
            widget_type: "pie",
            datasource_key: "cashflow_by_category",
            dataset,
          },
        ]}
        templateName="Board pack"
        templateDescription=""
        fromDate="2026-01-01"
        toDate="2026-01-31"
        generatedAt="2026-02-15T10:00:00"
      />,
    );
  }

  it("collapses the tail into one Other slice so chart and legend agree", () => {
    // Nine categories, cap FIVE: the legend must show five plus "Other", not five plus a
    // "+4 more" note over a chart that still drew nine differently-coloured slices.
    //
    // FIVE BECAUSE IT IS HERS. Her section 20 offers "Segmenten (top 5 * 8 * alles)" and six is
    // not among the three; her own donut lists four named shares and an Overig. The cap used to
    // be `SERIES_CAP`, which is the mobile screens' number and belongs to them.
    const dataset = Array.from({ length: 9 }, (_, i) => ({
      category: `Cat ${i}`,
      amount: 100 - i,
    }));
    const { container } = renderPie(dataset);
    const labels = Array.from(container.querySelectorAll(".report-chart-legend-label")).map(
      (el) => el.textContent,
    );
    // And FIVE means five SEGMENTS, which is what her ring draws: `dsl1..dsl5`, the fifth of them
    // Overig. The note above already read her drawing correctly; the number under it did not.
    expect(labels).toHaveLength(5);
    expect(labels.at(-1)).toBe("Other · 5 items");
    expect(container.querySelector(".report-chart-legend-more")).toBeNull();
  });

  it("gives Other the SUM of the tail, and head plus Other is the whole — collapsed, not omitted (#788 rule 51)", () => {
    /* Nine categories 100..92, cap five: four named (100, 99, 98, 97) and Other = 96+95+94+93+92
       = 470. The keys, the cap and the floor were gated in `pie-slices.test.ts`; the VALUE printed
       beside Other was read by no test — a fold that dropped the tail instead of summing it would
       have kept every label and lost € 470 from the ring. */
    const dataset = Array.from({ length: 9 }, (_, i) => ({
      category: `Cat ${i}`,
      amount: 100 - i,
    }));
    const { container } = renderPie(dataset);
    const rows = Array.from(container.querySelectorAll(".report-chart-legend-label")).map(
      (label) => ({
        name: label.textContent,
        value: label.parentElement?.querySelector("[data-legend-value]")?.textContent ?? "",
      }),
    );
    /* BY ITS FIRST WORD: the paper block (#789) gives Other its count — "Other · 5 items" — and
       this test is about the value beside it, whatever the label says after the word. */
    const isOther = (row: { name: string | null }) => (row.name ?? "").startsWith("Other");
    const other = rows.find(isOther);
    expect(other?.value).toBe(formatEur(470, "exact"));
    const head = rows.filter((row) => !isOther(row)).map((row) => row.value);
    expect(head).toEqual([100, 99, 98, 97].map((v) => formatEur(v, "exact")));
    // Head and Other together are the whole fixture: 394 + 470 = 864.
    expect(dataset.reduce((sum, row) => sum + row.amount, 0)).toBe(394 + 470);
  });

  it("leaves a short series alone — no Other slice when nothing is hidden", () => {
    const { container } = renderPie([
      { category: "Groceries", amount: 90 },
      { category: "Transport", amount: 40 },
    ]);
    const labels = Array.from(container.querySelectorAll(".report-chart-legend-label")).map(
      (el) => el.textContent,
    );
    expect(labels).toEqual(["Groceries", "Transport"]);
  });

  it("folds a share under 3% into Other at every cap, even 'all' — her #190", () => {
    /* "Een segment onder 3% is niet meer af te lezen en gaat altijd in Overig — ook bij Alles."
       Five categories, every segment asked for: the two under the floor become one Other. The
       shipped fold knew only the cap, so at `alles` it drew all five, two of them unreadable. */
    const { container } = renderPie(
      [
        { category: "Rent", amount: 60 },
        { category: "Food", amount: 20 },
        { category: "Fuel", amount: 17 },
        { category: "Stamps", amount: 2 },
        { category: "Gum", amount: 1 },
      ],
      { segments: 0 },
    );
    const labels = Array.from(container.querySelectorAll(".report-chart-legend-label")).map(
      (el) => el.textContent,
    );
    expect(labels).toEqual(["Rent", "Food", "Fuel", "Other · 2 items"]);
  });

  it("names a category it could not measure under the ring with her mark — F9, not a zero", () => {
    /* `?? 0` turned the hole into a zero and the `> 0` filter then dropped it: the legend listed
       one category over a ring that was supposedly whole. A null is not measured; it is named
       and given the mark, and F13's line under the block says what the mark means. */
    const { container } = renderPie([
      { category: "Rent", amount: 900 },
      { category: "Abroad", amount: null },
    ]);
    const labels = Array.from(container.querySelectorAll(".report-chart-legend-label")).map(
      (el) => el.textContent,
    );
    expect(labels).toEqual(["Rent", "Abroad"]);
    const values = Array.from(container.querySelectorAll("[data-legend-value]")).map(
      (el) => el.textContent,
    );
    expect(values[1]).toBe(NOT_MEASURED);
    expect(values[0]).not.toBe(NOT_MEASURED);
  });

  it("adds Other and the whole in whole cents, where floats lose one (#1850)", () => {
    /* Five tail amounts whose float sum prints a cent too many (…571.56); in minor units the tail
       is exactly 48,288,191,707,571.55 and the whole, with four heads of 9.9 trillion, .55 too. */
    const tail = [
      9881893659502.7, 9833731645294.02, 9658369580141.6, 9475073229656.8, 9439123592976.43,
    ];
    const { container } = renderPie([
      ...[0, 1, 2, 3].map((i) => ({ category: `Head ${i}`, amount: 9900000000000 })),
      ...tail.map((amount, i) => ({ category: `Tail ${i}`, amount })),
    ]);
    const other = Array.from(container.querySelectorAll(".report-chart-legend-label")).find(
      (label) => (label.textContent ?? "").startsWith("Other"),
    );
    expect(other?.parentElement?.querySelector("[data-legend-value]")?.textContent).toBe(
      formatEur(48288191707571.55, "exact"),
    );
    expect(container.textContent).toContain(formatEur(87888191707571.55, "exact"));
  });
});

// The four first-minute defects, as invariants rather than as prose. Each fails on the
// code as it was, so a regression is caught rather than re-discovered by a user.
describe("widget datasource defaults", () => {
  it("gives every widget type its own default, with no type falling through", async () => {
    // DEFECT 4. An unconditional `return` sat before the `custom_kpi` branch making it
    // unreachable, and `sankey`/`statement` had no branch at all — all three silently got
    // `cashflow_by_category` with metrics ["amount"] and rendered blank.
    const mod = await import("./report-builder-studio");
    const seen = new Map<string, string>();
    for (const type of ALL_WIDGET_TYPES) {
      const ds = mod.__testing.defaultDatasourceFor(type);
      expect(ds.key, `${type} has no datasource key`).toBeTruthy();
      expect(ds.metrics.length, `${type} has no metrics`).toBeGreaterThan(0);
      seen.set(type, `${ds.key}|${ds.metrics.join(",")}`);
    }
    // The three that used to fall through must no longer share the fallback's shape.
    const fallback = "cashflow_by_category|amount";
    for (const type of ["custom_kpi", "sankey", "statement"]) {
      expect(seen.get(type), `${type} still lands on the old fallback`).not.toBe(fallback);
    }
  });
});

describe("ReportPrintDocument cover — #648", () => {
  function renderNamed(name: string, description?: string) {
    return renderWithI18n(
      <ReportPrintDocument
        config={CONFIG}
        resolvedWidgets={RESOLVED}
        templateName={name}
        templateDescription={description ?? ""}
        fromDate="2026-01-01"
        toDate="2026-01-31"
        generatedAt="2026-02-15T10:00:00"
      />,
    );
  }

  it("names no other report above the title, because there is no line there any more", () => {
    /* THIS CASE USED TO BE ABOUT WHAT THE EYEBROW SAID. The eyebrow was a fixed string holding the
       FIRST built-in template's name, so a cashflow statement printed "Household cashflow" three
       lines above "Cashflow statement" — untrue on thirteen of the fourteen (#648). It was
       repaired to the generic word, and on 10 September 2026 the designer removed the line: the
       PDF's cover prints no eyebrow, so a sheet that drew one was showing a line the reader never
       receives.

       The defect it guarded against cannot come back through an element that is gone, and the
       assertion is now that it is gone — plus the half that always mattered, which is that each
       report's own name reaches its own title. */
    const a = renderNamed("Cashflow statement");
    const titleA = a.container.querySelector(".report-cover-title")?.textContent?.trim() ?? "";
    expect(a.container.querySelector(".report-cover-kicker")).toBeNull();
    a.unmount();

    const b = renderNamed("Net worth statement");
    const titleB = b.container.querySelector(".report-cover-title")?.textContent?.trim() ?? "";
    expect(b.container.querySelector(".report-cover-kicker")).toBeNull();
    b.unmount();

    expect(titleA).toContain("Cashflow statement");
    expect(titleB).toContain("Net worth statement");
    expect(titleA).not.toContain("Household cash flow");
    expect(titleB).not.toContain("Household cash flow");
  });

  it("borrows no description from another template", () => {
    const { container, unmount } = renderNamed("Cashflow statement");
    const subtitle = container.querySelector(".report-cover-subtitle");
    // With no description of its own the cover says nothing, rather than the first template's.
    expect(subtitle).toBeNull();
    unmount();
  });

  it("prints the period as a date, not as an ISO string", () => {
    const { container } = renderNamed("Cashflow statement", "Its own description");
    const period = container.querySelector(".report-cover-period")?.textContent ?? "";
    expect(period).not.toMatch(/\d{4}-\d{2}-\d{2}/);
    expect(period).toMatch(/2026/); // the year survives, on paper it has to
  });
});
