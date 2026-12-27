import { describe, expect, it } from "vitest";

import { compositionOf } from "./template-composition";
import type { ReportTemplateConfig } from "@/lib/types";

const config = {
  layout: [
    { widgetId: "n1", x: 0, y: 0, w: 6, h: 2 },
    { widgetId: "t1", x: 6, y: 0, w: 6, h: 4 },
  ],
  widgets: [
    {
      id: "n1",
      type: "note",
      datasource: { key: "", dimensions: [], metrics: [], filters: {} },
      style: { text: "July was the month the roof went.", showHeading: true, title: "Roof" },
    },
    {
      id: "t1",
      type: "table",
      datasource: {
        key: "top_merchants",
        dimensions: ["merchant"],
        metrics: ["amount"],
        filters: {},
      },
      style: { title: "Where it went" },
    },
  ],
  pages: [["n1", "t1"]],
} as unknown as ReportTemplateConfig;

describe("a template keeps the composition and not the sentence about July (§22)", () => {
  it("leaves the report filter behind (§23: niet in een sjabloon)", () => {
    const filtered = {
      ...config,
      filters: { exclude_account_ids: ["acc_1"], exclude_category_ids: ["cat_1"] },
    } as ReportTemplateConfig;
    const kept = compositionOf(filtered);
    expect(
      "filters" in kept,
      "a template goes to everyone; the accounts are this household's",
    ).toBe(false);
    expect(filtered.filters, "and the report it was read from keeps its own").toEqual({
      exclude_account_ids: ["acc_1"],
      exclude_category_ids: ["cat_1"],
    });
  });

  it("strips the note's text and keeps its place, heading and title", () => {
    const kept = compositionOf(config);
    const note = kept.widgets.find((w) => w.id === "n1");
    expect(note?.style).toEqual({ showHeading: true, title: "Roof" });
    expect(kept.layout, "the empty place stays, at its width").toEqual(config.layout);
    expect(kept.pages, "and on its page").toEqual(config.pages);
  });

  it("touches no other block", () => {
    const kept = compositionOf(config);
    expect(kept.widgets.find((w) => w.id === "t1")).toBe(config.widgets[1]);
  });

  it("does not write an empty text where none was", () => {
    const bare = { ...config, widgets: [{ ...config.widgets[0]!, style: { showHeading: false } }] };
    const kept = compositionOf(bare as ReportTemplateConfig);
    expect("text" in (kept.widgets[0]!.style ?? {})).toBe(false);
  });

  it("leaves the report it was read from untouched", () => {
    compositionOf(config);
    expect((config.widgets[0]!.style as { text?: string }).text).toBe(
      "July was the month the roof went.",
    );
  });
});
