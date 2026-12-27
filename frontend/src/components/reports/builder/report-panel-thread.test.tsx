/**
 * The panel follows you, and says which block it is editing (#688, her `3c`).
 *
 * THE DEFECT. The properties panel is the third card in a column whose first two have no height
 * cap, so on a long canvas it scrolled out of view while the block it edits stayed on screen — the
 * reader was setting something they could no longer see. And it named the block `w1`, which is the
 * one label the block itself does not show.
 *
 * HER RULING was to keep it at the fixed edge rather than float it — "zwevende panelen worden
 * lastig tegen paginaranden" — and to give it a visible thread to the selected block. With the two
 * in different columns the thread is not a drawn line: it is the SAME accent on both, and the
 * block's own title in the header. This asserts they are literally the same string, because two
 * borders that merely look alike today drift apart tomorrow.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ReportTemplateWidget } from "@/lib/types";

import { SELECTED_ACCENT } from "./layout-grid-canvas";
import { WidgetPropertiesPanel } from "./widget-properties-panel";

vi.mock("@/lib/i18n/context", () => ({
  useT: () => (key: string) => key,
}));

const WIDGET: ReportTemplateWidget = {
  id: "w1",
  type: "bar",
  datasource: {
    key: "cashflow_by_category",
    dimensions: ["month"],
    metrics: ["amount"],
    filters: {},
  },
  style: { title: "Where it went" },
} as unknown as ReportTemplateWidget;

describe("the panel names the block it is editing", () => {
  it("shows the block's own title, the one the canvas shows too", () => {
    render(<WidgetPropertiesPanel widget={WIDGET} onChange={vi.fn()} />);
    expect(screen.getByText("Where it went")).toBeInTheDocument();
  });

  it("falls back to the block's TYPE when it has no title — the canvas's word, never `w1`", () => {
    /* Her ruling: "`Widget ID: w1` weg, geen vervanging" — an id is a key, not a name. The canvas
       has named an untitled block by its type since #688; the panel still printed the id
       (status of 14 September, slice 7: the one GEBOUWD row the second reader could not confirm). */
    const untitled = { ...WIDGET, style: { title: "  " } } as ReportTemplateWidget;
    render(<WidgetPropertiesPanel widget={untitled} onChange={vi.fn()} />);
    expect(screen.queryByText("w1")).toBeNull();
    expect(screen.getByText("reports.builderUi.widgetType.bar.label")).toBeInTheDocument();
  });

  it("marks which block it is editing, so the pairing is readable from outside", () => {
    render(<WidgetPropertiesPanel widget={WIDGET} onChange={vi.fn()} />);
    expect(document.querySelector("[data-editing]")?.getAttribute("data-editing")).toBe("w1");
  });
});

describe("the ring belongs to the block, and the panel says the name", () => {
  it("does not put the block's selection ring on the panel as well", () => {
    /* IT USED TO, and this test used to require it. Measured on the running builder on 31 August:
       a 2px ring inside a panel that already carries a 1px border, one pixel apart, on a screen
       whose blocks have no frames at all. The thread her drawing draws is the block's NAME at the
       top of the panel — asserted by the first describe in this file — not a repeated mark. */
    render(<WidgetPropertiesPanel widget={WIDGET} onChange={vi.fn()} />);
    const panel = document.querySelector("[data-editing]");
    expect(panel, "the panel has to be on the page before its class means anything").not.toBeNull();
    expect(panel!.className).not.toContain(SELECTED_ACCENT);
  });

  it("is one string in one file, not a literal re-typed where it is used", async () => {
    // If someone re-types the class, this stops being one decision.
    const canvasSource = await import("node:fs").then((fs) =>
      fs.readFileSync("src/components/reports/builder/layout-grid-canvas.tsx", "utf8"),
    );
    const uses = canvasSource.split("SELECTED_ACCENT").length - 1;
    expect(uses, "defined once and used at the block").toBeGreaterThan(1);
    // The literal may appear ONCE — in the export that defines it — and nowhere else.
    expect(canvasSource.split(`"${SELECTED_ACCENT}"`).length - 1).toBe(1);
  });
});
