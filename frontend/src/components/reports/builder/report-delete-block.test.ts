import { describe, expect, it } from "vitest";

import type { ReportTemplateConfig } from "@/lib/types";
import { withoutWidgets } from "./report-builder-studio";

/**
 * Deleting a block may not quietly change what the report counts.
 *
 * MEASURED ON THE RUNNING BUILDER, 2 September: `deleteWidget` — the ✕ on the block and the
 * "Blok verwijderen" in the inspector, which is how one block is actually removed — rebuilt the
 * config from `{widgets, layout}`. Every other key went with the block: `pages`, the reader's own
 * page assignment (her §21), and `filters`, the report filter (her §23). Deleting several blocks
 * spread the config and kept both, so one screen held two answers to one question.
 *
 * `filters` IS THE ONE THAT MOVES A NUMBER. A report narrowed to two accounts widens to all of
 * them the moment a block is deleted, with nothing on the sheet saying so — the same class of
 * fault as a block whose scope is not stated, and it survived because nothing asserted it.
 */
const CONFIG: ReportTemplateConfig = {
  widgets: [
    { id: "w1", type: "table", datasource: { key: "a", dimensions: [], metrics: [], filters: {} } },
    { id: "w2", type: "pie", datasource: { key: "b", dimensions: [], metrics: [], filters: {} } },
    { id: "w3", type: "line", datasource: { key: "c", dimensions: [], metrics: [], filters: {} } },
  ],
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "w2", x: 0, y: 4, w: 6, h: 4 },
    { widgetId: "w3", x: 6, y: 4, w: 6, h: 4 },
  ],
  pages: [["w1", "w2"], ["w3"]],
  filters: { account_ids: [7, 9] },
} as ReportTemplateConfig;

describe("taking a block out of a report", () => {
  it("keeps the report filter, whether one block goes or several", () => {
    expect(withoutWidgets(CONFIG, new Set(["w2"])).filters).toEqual({ account_ids: [7, 9] });
    expect(withoutWidgets(CONFIG, new Set(["w2", "w3"])).filters).toEqual({ account_ids: [7, 9] });
  });

  it("keeps the page assignment, minus the block, and drops a sheet that empties", () => {
    expect(withoutWidgets(CONFIG, new Set(["w2"])).pages).toEqual([["w1"], ["w3"]]);
    // w3 was alone on sheet two: the sheet goes with it rather than staying as an empty page.
    expect(withoutWidgets(CONFIG, new Set(["w3"])).pages).toEqual([["w1", "w2"]]);
  });

  it("removes the block from both arrays and repacks what is left", () => {
    const next = withoutWidgets(CONFIG, new Set(["w1"]));
    expect(next.widgets.map((w) => w.id)).toEqual(["w2", "w3"]);
    expect(next.layout.map((s) => s.widgetId)).toEqual(["w2", "w3"]);
    // Repacked from the top: the two survivors share the first row rather than keeping y=4.
    expect(next.layout.every((slot) => slot.y === 0)).toBe(true);
  });

  it("leaves a config that never had pages without inventing one", () => {
    // Built WITHOUT the key rather than with an undefined one: `{...config, pages: undefined}`
    // still carries `pages`, so asserting on that would pass whatever the function did.
    const flat = Object.fromEntries(
      Object.entries(CONFIG).filter(([key]) => key !== "pages"),
    ) as ReportTemplateConfig;
    expect("pages" in withoutWidgets(flat, new Set(["w1"]))).toBe(false);
  });
});
