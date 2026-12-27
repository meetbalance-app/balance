import type { ReportTemplateConfig } from "@/lib/types";

/**
 * WHAT A TEMPLATE KEEPS OF A REPORT — her §22, last line:
 *
 *   "niet mee in een sjabloon — een sjabloon bewaart de compositie, de zin over juli hoort bij
 *    dít rapport."
 *
 * So the note block travels and its text does not: the empty place stays, with its heading choice
 * and its width, and the next report typed into it starts from "Klik en typ". Every other block is
 * composition already — a datasource and a drawing, nothing that belongs to one month.
 *
 * THE REPORT FILTER STAYS BEHIND TOO — her §23: "niet in een sjabloon: rekeningen zijn van een
 * huishouden, een sjabloon gaat naar iedereen." Measured 13 September: the spread carried it, so a
 * template saved from a filtered report opened every later report with this household's accounts
 * left out.
 */
export function compositionOf(config: ReportTemplateConfig): ReportTemplateConfig {
  const composition: ReportTemplateConfig = {
    ...config,
    widgets: config.widgets.map((widget) => {
      if (widget.type !== "note" || !widget.style || !("text" in widget.style)) return widget;
      const style = { ...widget.style };
      delete style.text;
      return { ...widget, style };
    }),
  };
  delete composition.filters;
  return composition;
}
