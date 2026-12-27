/**
 * The gallery shows the reader's own report, not a description of one (#688, her `3f`).
 *
 * WHY IT IS NOT A FIGURE. Her card carries one amount per template — `€ 55.472,76 · jan–aug`. That
 * amount does not exist: of the fourteen presets, four lead with a `kpi` and carry one figure; the
 * other ten lead with a sankey, statement, line, radar, table, area or scatter, which carry a
 * series. `household_cashflow` — the very card she drew the amount on — leads with a sankey.
 *
 * Putting an amount there would mean deciding, fourteen times, which number "represents" a
 * template. That is the shape the €20,000 came from: a figure whose definition nobody wrote down.
 * So the row draws the template's LEADING BLOCK with real data instead. Same renderer as the canvas
 * and the page; no new figure, no new definition.
 *
 * The owner ruled on it in those terms: "A is veertien keer een getal kiezen dat een sjabloon
 * vertegenwoordigt, en dat is precies waar de €20.000 vandaan kwam. B voegt geen definitie toe."
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";

import { widgetQuestion } from "./resolution-scope";
import {
  GALLERY_PROBE_LIMIT,
  GALLERY_WIDGET_PREFIX,
  REPORT_TEMPLATE_PRESETS,
  galleryProbeConfig,
  isGalleryWidgetId,
} from "./template-presets";
import { TemplateLibrary } from "./template-library";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

const LEAD: ReportTemplateWidget = {
  id: "w1",
  type: "table",
  datasource: { key: "transactions_by_category", dimensions: ["category"], metrics: ["amount"] },
  style: { title: "Where it went" },
} as unknown as ReportTemplateWidget;

function answer(): ReportResolvedWidget {
  return {
    widget_id: `${GALLERY_WIDGET_PREFIX}t1`,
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
    },
    dataset: [
      { category: "Groceries", amount: 100 },
      { category: "Energy", amount: 60 },
    ],
  } as unknown as ReportResolvedWidget;
}

const LEAD_KEY = widgetQuestion(LEAD);

function library(leadAnswers?: Map<string, ReportResolvedWidget>) {
  return renderWithI18n(
    <TemplateLibrary
      items={[
        {
          id: "t1",
          name: "Household cashflow",
          description: "The whole household story.",
          source: "system",
          blocks: 6,
          leadWidget: LEAD,
        },
        { id: "t2", name: "Second", description: "Another one.", source: "system", blocks: 3 },
      ]}
      activeId="t2"
      onSelect={vi.fn()}
      onStartBlank={vi.fn()}
      leadAnswers={leadAnswers}
      leadKeyOf={widgetQuestion}
    />,
  );
}

describe("one request, one leading block per template", () => {
  it("asks for the block the LAYOUT leads with, not whichever is first in the array", () => {
    const config = {
      layout: [{ widgetId: "b", x: 0, y: 0, w: 6, h: 3 }],
      widgets: [
        { id: "a", type: "table", datasource: { key: "x" } },
        { id: "b", type: "kpi", datasource: { key: "y" } },
      ],
    } as never;
    const probe = galleryProbeConfig([{ id: "t1", config }], widgetQuestion);
    expect(probe.widgets).toHaveLength(1);
    expect(probe.widgets[0]?.type).toBe("kpi");
  });

  it("fits every shipped preset into a single config", () => {
    const probe = galleryProbeConfig(
      REPORT_TEMPLATE_PRESETS.map((preset) => ({ id: preset.id, config: preset.config })),
      widgetQuestion,
    );
    /* 14 templates, 82 blocks between them — and FEWER than fourteen questions, because several
       presets lead with the same one. Deduplicating is not an optimisation here: it is what lets a
       forked draft inherit an answer instead of re-asking the whole gallery on the first edit. */
    expect(probe.widgets.length).toBeLessThan(REPORT_TEMPLATE_PRESETS.length);
    expect(probe.widgets.length).toBeGreaterThan(1);
    expect(new Set(probe.widgets.map(widgetQuestion)).size).toBe(probe.widgets.length);
    expect(new Set(probe.widgets.map((w) => w.id)).size).toBe(probe.widgets.length);
  });

  it("marks its own answers, so a canvas widget can never be taken for one", () => {
    expect(isGalleryWidgetId(`${GALLERY_WIDGET_PREFIX}0`)).toBe(true);
    expect(isGalleryWidgetId("w1")).toBe(false);
  });

  it("does not let one reader's fifty saved templates become fifty blocks", () => {
    const many = Array.from({ length: 50 }, (_, i) => ({
      id: `t${i}`,
      config: {
        layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 3 }],
        widgets: [{ id: "w1", type: "kpi", datasource: { key: "x" } }],
      } as never,
    }));
    // The cap is imported, not retyped: a limit written down twice goes wrong in one of the two.
    // Fifty templates asking ONE question between them is one block, so the cap is measured on
    // fifty distinct ones.
    const distinct = many.map((entry, i) => ({
      id: entry.id,
      config: {
        layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 3 }],
        widgets: [{ id: "w1", type: "kpi", datasource: { key: `x${i}` } }],
      } as never,
    }));
    expect(galleryProbeConfig(distinct, widgetQuestion).widgets.length).toBe(GALLERY_PROBE_LIMIT);
    expect(GALLERY_PROBE_LIMIT).toBeLessThan(50);
  });
});

describe("the row draws the block, or nothing at all", () => {
  it("draws the leading block with the reader's own rows", () => {
    const { unmount } = library(new Map([[LEAD_KEY, answer()]]));
    const preview = document.querySelector('[data-template-preview="t1"]');
    expect(preview, "a template with an answer shows it").not.toBeNull();
    expect(preview?.textContent).toContain("Groceries");
    unmount();
  });

  it("shows no picture for a template with no answer — never a placeholder shape", () => {
    const { unmount } = library(new Map([[LEAD_KEY, answer()]]));
    expect(document.querySelector('[data-template-preview="t2"]')).toBeNull();
    unmount();
  });

  it("shows no pictures at all before the probe answers", () => {
    const { unmount } = library(undefined);
    expect(document.querySelectorAll("[data-template-preview]").length).toBe(0);
    unmount();
  });

  it("says how many blocks the template holds, so one picture is not read as the report", () => {
    const { unmount } = library(new Map([[LEAD_KEY, answer()]]));
    expect(document.body.textContent).toContain("6 blocks");
    unmount();
  });
});

describe("starting blank is still there, and is no longer the front door", () => {
  it("says how big each report is, and offers no badge she did not draw", () => {
    /* WHAT THIS USED TO ASSERT, and why it is gone: a "use this" pill on the first row. Measured
       against her drawing on 31 August, the row carries a name, a scope, a description and
       `n blokken · m pagina's` — and nothing else. The pill was ours, and a recommendation that
       nothing computes is a recommendation about the array order. Its key is gone from en.json
       too, so this names the string rather than reading it out of the corpus. */
    const { unmount } = library(new Map([[LEAD_KEY, answer()]]));
    expect(document.body.textContent).not.toContain("use this");
    expect(document.body.textContent).toContain("blocks");
    unmount();
  });

  it("puts 'or start blank' after the templates, not above them", () => {
    const { unmount } = library(new Map([[LEAD_KEY, answer()]]));
    const blank = Array.from(document.querySelectorAll("button")).find((b) =>
      (b.textContent ?? "").includes(en.reports.builderUi.templateOrStartBlank),
    );
    expect(blank, "starting blank must remain possible").toBeDefined();
    const firstTemplate = document.querySelector('[data-template-preview="t1"]');
    expect(
      firstTemplate && blank
        ? firstTemplate.compareDocumentPosition(blank) & Node.DOCUMENT_POSITION_FOLLOWING
        : 0,
      "the blank start comes after the templates",
    ).toBeTruthy();
    unmount();
  });
});
