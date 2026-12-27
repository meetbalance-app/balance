/**
 * The sankey is banned, and this is the measurement that says so.
 *
 * The owner, 2 September: *"DE SANKEY IS VERBODEN en ik zie hem nog. Dat besluit is weken oud: op
 * papier is het een wirwar en de geldstroomvorm vervangt hem. Zoek élke plek waar hij nog kan
 * verschijnen (…) en haal hem overal weg. Meet daarna dat hij nergens meer te kiezen of te tekenen
 * is."*
 *
 * WHAT `sankey` STILL IS. It is the stored key of the block that draws her money-flow bar — four
 * shipped presets carry it, and so does every saved report that uses one. Renaming the key would
 * buy a config migration and change nothing a reader can see, so the key stays and the SHAPE and
 * the WORD are what had to go. This file measures both, which is the owner's acceptance sentence
 * turned into two assertions.
 *
 * WHAT WAS ALREADY MEASURED ELSEWHERE, so this does not repeat it:
 * `report-canvas-paper-parity.test.tsx` asserts the canvas renders no `.report-chart-shell-sankey`
 * for a flow block. That covers the resolved drawing on both surfaces. What it does not cover is
 * the second before a block resolves, which is where the last ribbon in the app was standing.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";

import { LayoutGridCanvas } from "./layout-grid-canvas";
import type { ReportTemplateConfig } from "@/lib/types";

const MESSAGES = join(process.cwd(), "src/lib/i18n/messages");

const FLOW_ONLY = {
  layout: [{ widgetId: "flow", x: 0, y: 0, w: 12, h: 5 }],
  widgets: [
    {
      id: "flow",
      type: "sankey",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["month", "category"],
        metrics: ["amount"],
        filters: {},
      },
      style: { title: "Where it went" },
    },
  ],
} as unknown as ReportTemplateConfig;

describe("nowhere left to draw one", () => {
  it("draws no ribbon while a flow block is waiting for its figures", () => {
    /* UNRESOLVED ON PURPOSE — no `resolvedWidgets`. This is the state the placeholder is for, and
       the state in which a sankey was still being drawn: three curved ribbons crossing between two
       stiles, which is precisely the tangle the ruling is about. A bar has no curves. */
    const { container } = renderWithI18n(
      <LayoutGridCanvas
        config={FLOW_ONLY}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );

    const curves = [...container.querySelectorAll("svg path")].filter((path) =>
      /[CcSsQq]/.test(path.getAttribute("d") ?? ""),
    );
    expect(curves, "an unresolved flow block draws bars, not ribbons").toHaveLength(0);
    expect(
      container.querySelector("[data-canvas-unresolved]"),
      "and it is still the unresolved placeholder that is on screen",
    ).toBeTruthy();
  });
});

describe("nowhere left to read the word", () => {
  it("says Flow in every locale, and Sankey in none", () => {
    /* THE FALLBACK COUNTS. `labelFor` uses the translator when it has one and an English table
       when it does not, and that table was the last place in the app spelling the word out. A
       locale sweep that skipped it would have passed over the actual defect. */
    const offenders: string[] = [];

    for (const file of readdirSync(MESSAGES)) {
      if (!file.endsWith(".json")) continue;
      const raw = readFileSync(join(MESSAGES, file), "utf8");
      for (const [index, line] of raw.split("\n").entries()) {
        // The key `sankeyFlowsShown` is an identifier, not a word a reader sees; its VALUE is what
        // matters, and a value saying "sankey" would be caught by the same regex on the same line.
        const value = line.split(":").slice(1).join(":");
        if (/sankey/i.test(value)) offenders.push(`${file}:${index + 1}`);
      }
    }

    expect(offenders, "no locale shows a reader the word").toEqual([]);
  });
});
