import { describe, expect, it } from "vitest";

import type { ReportTemplateConfig } from "@/lib/types";
import { pagesAfterReorder } from "./page-moves";
import { reorderedConfig } from "./report-builder-studio";

/**
 * Dragging a block may not quietly change what the report counts — the drag's twin of
 * `report-delete-block.test.ts`.
 *
 * MEASURED 13 September (status readers, §6 row 75): `reorderWidgets` rebuilt the config from
 * `{widgets, layout}`. The report filter (§23), the comparison switch — absent reads ON — and the
 * reader's page assignment (§21) all went with the first drag, and nothing on the sheet said so.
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
  compare: false,
} as ReportTemplateConfig;

describe("dragging a block to another place", () => {
  it("keeps the report filter and the comparison switch", () => {
    const next = reorderedConfig(CONFIG, ["w2", "w1", "w3"], { activeId: "w2", overId: "w1" });
    expect(next.layout.map((slot) => slot.widgetId)).toEqual(["w2", "w1", "w3"]);
    expect(next.widgets.map((widget) => widget.id)).toEqual(["w2", "w1", "w3"]);
    expect(next.filters, "a narrowed report stays narrowed").toEqual({ account_ids: [7, 9] });
    expect(next.compare, "off stays off — absent reads on").toBe(false);
  });

  it("keeps the page assignment, with the dragged block where it was dropped", () => {
    // Within a sheet: w2 dropped on w1, coming from below it — before it.
    expect(
      reorderedConfig(CONFIG, ["w2", "w1", "w3"], { activeId: "w2", overId: "w1" }).pages,
    ).toEqual([["w2", "w1"], ["w3"]]);
    // Across sheets: w1 dropped on w3, coming from above it — after it, on w3's sheet.
    expect(
      reorderedConfig(CONFIG, ["w2", "w3", "w1"], { activeId: "w1", overId: "w3" }).pages,
    ).toEqual([["w2"], ["w3", "w1"]]);
  });

  it("drops a sheet the drag emptied, and leaves a flowed report without inventing pages", () => {
    expect(pagesAfterReorder([["w1"], ["w2", "w3"]], "w1", "w2", ["w2", "w1", "w3"])).toEqual([
      ["w2", "w1", "w3"],
    ]);
    const flat = Object.fromEntries(
      Object.entries(CONFIG).filter(([key]) => key !== "pages"),
    ) as ReportTemplateConfig;
    expect(
      "pages" in reorderedConfig(flat, ["w2", "w1", "w3"], { activeId: "w2", overId: "w1" }),
    ).toBe(false);
  });
});
