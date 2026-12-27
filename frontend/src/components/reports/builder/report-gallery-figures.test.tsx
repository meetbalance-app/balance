/**
 * Rule 50: the gallery draws a block, never a number that "represents" a template.
 *
 * Every euro on a shelf tile is a row the probe served for that template's leading block. A sum,
 * a share or a row count priced as money is a figure nobody measured — the shape the €20,000 came
 * from, a number whose definition nobody wrote down. And a template the probe did not answer shows
 * no picture at all: a placeholder shape reads as data, so the silence is a stated fact instead.
 */
import { describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";
import { formatEur } from "@/lib/utils";

import { widgetQuestion } from "./resolution-scope";
import { TemplateLibrary, type LibraryTemplateItem } from "./template-library";
import { GALLERY_PROBE_LIMIT, GALLERY_WIDGET_PREFIX, galleryProbeConfig } from "./template-presets";

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

/** Three rows, so the tile shows two and the sums 160 and 200 are both provably absent. */
const ROWS = [
  { category: "Groceries", amount: 100 },
  { category: "Energy", amount: 60 },
  { category: "Transport", amount: 40 },
];

/** A leading block asking one question; the question is the source key. */
function lead(sourceKey: string): ReportTemplateWidget {
  return {
    id: "w1",
    type: "table",
    datasource: { key: sourceKey, dimensions: ["category"], metrics: ["amount"] },
  } as unknown as ReportTemplateWidget;
}

/** The probe's answer to that question: a gallery-minted widget id carrying the served rows. */
function answer(widgetId: string, sourceKey: string): ReportResolvedWidget {
  return {
    widget_id: widgetId,
    widget_type: "table",
    datasource_key: sourceKey,
    total_rows: ROWS.length,
    question: {
      datasource_key: sourceKey,
      dimensions: ["category"],
      metrics: ["amount"],
      filters: {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
    },
    dataset: ROWS,
  } as unknown as ReportResolvedWidget;
}

/** Every amount in a subtree, as the reader reads it (the lens of report-canvas-paper-parity). */
function amounts(scope: ParentNode): string[] {
  return ((scope.textContent ?? "").match(/€\s?−?-?[\d.,]+/g) ?? []).map((s) =>
    s.replace(/\s+/g, " ").trim(),
  );
}

function shelf(items: LibraryTemplateItem[], leadAnswers: Map<string, ReportResolvedWidget>) {
  return renderWithI18n(
    <TemplateLibrary
      items={items}
      activeId={items[0]?.id ?? ""}
      onSelect={vi.fn()}
      onStartBlank={vi.fn()}
      leadAnswers={leadAnswers}
      leadKeyOf={widgetQuestion}
    />,
  );
}

describe("the tile's figures are the served rows, never a number that represents the template", () => {
  it("draws only amounts a served row carries — never a sum, a share or a count priced as money", () => {
    const widget = lead("transactions_by_category");
    const served = answer(`${GALLERY_WIDGET_PREFIX}0`, "transactions_by_category");
    const { unmount } = shelf(
      [
        {
          id: "t1",
          name: "Household cashflow",
          description: "The whole household story.",
          source: "system",
          builtin: true,
          blocks: 6,
          leadWidget: widget,
        },
      ],
      new Map([[widgetQuestion(widget), served]]),
    );
    const tile = document.querySelector('[data-template-preview="t1"]');
    expect(tile, "a template with an answer shows it").not.toBeNull();
    const shown = amounts(tile!);
    /* THE INSTRUMENT: a tile with no amounts passes a subset check on nothing. */
    expect(shown.length, "the tile drew amounts").toBeGreaterThan(0);
    const allowed = new Set(ROWS.map((row) => formatEur(row.amount, "exact")));
    const invented = shown.filter((value) => !allowed.has(value));
    expect(invented, `figures no served row carries: ${invented.join(" · ")}`).toEqual([]);
    /* The number that would "represent" the template is exactly what must be absent: the sum of
       the served rows, and the sum of the two rows the tile shows. The pie tile's share
       (`Groceries · 50%`) is that block's own slice definition, not a euro, and stays outside. */
    expect(shown).not.toContain(formatEur(200, "exact"));
    expect(shown).not.toContain(formatEur(160, "exact"));
    unmount();
  });

  it("gives the 21st distinct question no picture and no shape, and a 22nd that repeats a question inherits one", () => {
    const N = GALLERY_PROBE_LIMIT + 2;
    const entries = Array.from({ length: N }, (_, i) => {
      // The last one asks the first one's question.
      const widget = lead(`src${i === N - 1 ? 0 : i}`);
      return {
        id: `t${i}`,
        widget,
        config: {
          layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 3 }],
          widgets: [widget],
        } as never,
      };
    });
    const probe = galleryProbeConfig(
      entries.map(({ id, config }) => ({ id, config })),
      widgetQuestion,
    );
    expect(probe.widgets.length, "the cap is imported, not retyped").toBe(GALLERY_PROBE_LIMIT);
    /* The studio's own keying (report-builder-studio.tsx, the gallery effect): by QUESTION, so a
       row finds its answer by what it asks rather than by which template it belongs to. */
    const leadAnswers = new Map<string, ReportResolvedWidget>();
    for (const asked of probe.widgets) {
      leadAnswers.set(widgetQuestion(asked), answer(asked.id, asked.datasource!.key));
    }
    const { unmount } = shelf(
      entries.map(({ id, widget }, i) => ({
        id,
        name: `Template ${i}`,
        description: "",
        source: "system" as const,
        builtin: true,
        blocks: 1,
        leadWidget: widget,
      })),
      leadAnswers,
    );
    const rows = Array.from(document.querySelectorAll("article"));
    expect(rows.length, "every template keeps its row").toBe(N);
    expect(
      document.querySelectorAll("[data-template-preview]").length,
      "twenty answered questions and one inherited answer",
    ).toBe(GALLERY_PROBE_LIMIT + 1);
    const twentyFirst = rows[GALLERY_PROBE_LIMIT]!;
    expect(twentyFirst.textContent).toContain(`Template ${GALLERY_PROBE_LIMIT}`);
    expect(
      twentyFirst.querySelector("[data-template-preview]"),
      "the 21st distinct question has no picture",
    ).toBeNull();
    expect(
      twentyFirst.querySelector("[data-template-portrait], svg"),
      "and no shape standing in for one",
    ).toBeNull();
    const twentySecond = document.querySelector(`[data-template-preview="t${N - 1}"]`);
    expect(
      twentySecond,
      "a 22nd asking the 1st's question inherits its answer — the key is the question, not the id",
    ).not.toBeNull();
    /* And what it inherited is the served rows, not a stand-in. */
    expect(amounts(twentySecond!)).toEqual([formatEur(100, "exact"), formatEur(60, "exact")]);
    unmount();
  });
});
