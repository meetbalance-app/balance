/**
 * Her library of loose blocks — §7 and §8, as delivered on 12 September 2026: "Elf typeknoppen
 * plus Toelichting, dus LOSSE BLOKKEN · 12", in her order, with the Sparkline real and the Meter
 * gone ("Gauge vervalt op 3 september, dus hij hoort er ook bij mij niet te staan").
 */
import { describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import { renderWithI18n } from "@/test/render";

import { WidgetPalette } from "./widget-palette";

const B = en.reports.builderUi;

function typesOf(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll("[data-add-widget]")).map(
    (el) => el.getAttribute("data-add-widget") ?? "",
  );
}

/* Her twelve, and since #1668 the Insights table as a thirteenth (her answer to #1662, section 8:
   "dit is bouwwerk"), after the statement and before the note, which stands apart. */
describe("LOSSE BLOKKEN · 13", () => {
  it("counts twelve typed buttons and the note, in her order", () => {
    const { container } = renderWithI18n(<WidgetPalette onAdd={vi.fn()} />);
    expect(typesOf(container)).toEqual([
      "sankey",
      "line",
      "bar",
      "stacked_bar",
      "pie",
      "radar",
      "table",
      "kpi",
      "scatter",
      "sparkline",
      "statement",
      "years_table",
      "note",
    ]);
    expect(container.querySelector("[data-library-section='blocks']")?.textContent).toBe(
      `${B.paletteTitle} · 13`,
    );
  });

  it("no longer offers the two stand-ins that filled her Sparkline and Meter slots", () => {
    const { container } = renderWithI18n(<WidgetPalette onAdd={vi.fn()} />);
    expect(typesOf(container)).not.toContain("area");
    expect(typesOf(container)).not.toContain("custom_kpi");
  });

  it("finds the sparkline by its name and keeps the count honest under a search", () => {
    const { container } = renderWithI18n(<WidgetPalette onAdd={vi.fn()} query="spark" />);
    expect(typesOf(container)).toEqual(["sparkline"]);
    expect(container.querySelector("[data-library-section='blocks']")?.textContent).toBe(
      `${B.paletteTitle} · 1`,
    );
  });
});
