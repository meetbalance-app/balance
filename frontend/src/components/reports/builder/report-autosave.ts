import type { ReportTemplateConfig } from "@/lib/types";

/**
 * What "saving itself" and "a resting point" mean, as two signatures.
 *
 * Her §19 draws a line the old builder had no reason to draw: **a report saves on every change, and
 * a VERSION is only closed by a structural one.** "Een sessie met alleen tekstwijzigingen maakt geen
 * versie." So retyping a block title all afternoon leaves one version and a hundred saves.
 *
 * Both signatures are strings rather than deep comparisons because that is what the caller needs:
 * a ref holding the last value, and `!==`.
 */

/** Everything a save must persist. Any difference here is a PATCH. */
export function saveSignature(input: {
  name: string;
  description: string;
  config: ReportTemplateConfig;
}): string {
  return JSON.stringify([input.name, input.description, input.config]);
}

/**
 * Everything a VERSION is about: which blocks, of what type, reading what, in what arrangement.
 *
 * DELIBERATELY BLIND TO: the report's name and description, and a widget's `style` — the title,
 * the subtitle, the colour and the number format. Those are the "tekstwijzigingen" her rule names.
 * A block's `datasource` is structural in full, because changing a metric changes what the report
 * COUNTS, and a version that cannot tell you the figures moved is worse than no version.
 */
export function structuralSignature(config: ReportTemplateConfig): string {
  const widgets = (config.widgets ?? []).map((widget) => [
    widget.id,
    widget.type,
    widget.datasource,
  ]);
  const layout = (config.layout ?? []).map((item) => [
    item.widgetId,
    item.x,
    item.y,
    item.w,
    item.h,
  ]);
  return JSON.stringify([widgets, layout]);
}
