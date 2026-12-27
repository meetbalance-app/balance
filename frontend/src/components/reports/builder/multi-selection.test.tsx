/**
 * More than one block, and what the panel says then (§2 of
 * `besluiten/ANTWOORD-leeg-blok-selectie-ongedaan.md`):
 *
 *   "Shift-klik of cmd-klik voegt een blok aan de selectie toe, en haalt het er weer af. Elk
 *    geselecteerd blok krijgt zijn eigen ring. Bij meer dan één selectie verandert het
 *    instellingenpaneel: het toont het AANTAL, en alleen wat voor alle blokken tegelijk geldt —
 *    naar pagina (1, 2, 3, nieuw) en verwijderen. Titel, bron en segmentatie blijven per blok, want
 *    die zijn per blok verschillend; het paneel zegt dat ook."
 *
 * REACHING HER OWN DRAWING'S BRANCH TOOK A CORRECTION FIRST, and it is the kind this harness keeps
 * making: `page.keyboard.down("Shift")` around a programmatic `.click()` does nothing, because the
 * synthesized event carries `shiftKey: false`. Her `additive = e.shiftKey || e.metaKey` read false,
 * the second click simply moved the selection, and the state came back looking single — which would
 * have been written down as "her multi-selection is not drawn", about a branch that draws.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";
import { act } from "react";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateConfig } from "@/lib/types";
import { LayoutGridCanvas } from "./layout-grid-canvas";
import { MultiSelectionPanel } from "./multi-selection-panel";

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === "undefined") {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
});

function block(id: string, title: string) {
  return {
    id,
    type: "table" as const,
    datasource: { key: "cashflow_by_category", dimensions: [], metrics: [], filters: {} },
    style: { title },
  };
}

const THREE: ReportTemplateConfig = {
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "w2", x: 0, y: 4, w: 12, h: 4 },
    { widgetId: "w3", x: 0, y: 8, w: 12, h: 4 },
  ],
  widgets: [block("w1", "First"), block("w2", "Second"), block("w3", "Third")],
};

describe("the sheet carries a selection, not a selected one", () => {
  it("rings every chosen block", () => {
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={THREE}
        selectedWidgetId="w1"
        selectedWidgetIds={["w1", "w3"]}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    const ringed = Array.from(document.querySelectorAll("article[data-widget-id]")).filter((node) =>
      node.className.includes("ring-2"),
    );
    expect(ringed.map((node) => node.getAttribute("data-widget-id"))).toEqual(["w1", "w3"]);
    view.unmount();
  });

  it("hands the modifier up with the click, not separately", async () => {
    /* A selection that reads the keyboard on its own can disagree with the gesture that made it —
       which is exactly how the harness's first attempt at this state failed. */
    const seen: Array<[string, boolean | undefined]> = [];
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={THREE}
        selectedWidgetId={null}
        onSelect={(id, additive) => seen.push([id, additive])}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    const second = document.querySelector<HTMLElement>('article[data-widget-id="w2"]');
    await act(async () => {
      second?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      second?.dispatchEvent(new MouseEvent("click", { bubbles: true, shiftKey: true }));
      await Promise.resolve();
    });
    expect(seen).toEqual([
      ["w2", false],
      ["w2", true],
    ]);
    view.unmount();
  });
});

describe("the panel when more than one is chosen", () => {
  it("shows the count, the pages, the delete — and why the rest is not there", () => {
    const view = renderWithI18n(
      <MultiSelectionPanel
        flat
        count={2}
        pageCount={3}
        onMoveToPage={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    expect(document.querySelector("[data-multi-selection]")?.textContent).toContain("2 blocks");
    expect(
      Array.from(document.querySelectorAll("[data-multi-page]")).map((node) =>
        node.getAttribute("data-multi-page"),
      ),
      "her four: the pages that exist, plus one new one",
    ).toEqual(["1", "2", "3", "new"]);
    expect(document.querySelector("[data-multi-delete]")).toBeTruthy();
    expect(
      document.body.textContent,
      "a panel that merely HID the per-block fields would read as broken",
    ).toContain("per block");
    view.unmount();
  });

  it("closes from its own corner, and closing releases the selection (her §4, L8-20)", () => {
    const onClose = vi.fn();
    const view = renderWithI18n(
      <MultiSelectionPanel
        flat
        count={2}
        pageCount={1}
        onMoveToPage={vi.fn()}
        onDelete={vi.fn()}
        onClose={onClose}
      />,
    );
    const close = document.querySelector("[data-multi-close]") as HTMLButtonElement | null;
    expect(close, "Escape was the only way out").not.toBeNull();
    close!.click();
    expect(onClose).toHaveBeenCalledTimes(1);
    view.unmount();
  });

  it("offers no title, source or segmentation", () => {
    const view = renderWithI18n(
      <MultiSelectionPanel
        flat
        count={2}
        pageCount={1}
        onMoveToPage={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    expect(document.querySelectorAll("input").length, "nothing here is per block").toBe(0);
    view.unmount();
  });
});
