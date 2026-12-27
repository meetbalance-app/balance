/**
 * HER RULE 70 (#1269, her answer of 21 September 2026): "Is de x-as een datum, dan is de vorm een
 * lijn. Een staaf claimt een vak; een datum is een punt."
 *
 * A LOOSE DATE, in this model, is the `date` dimension: the planner's day grain, one row per
 * booking or snapshot day, keyed `YYYY-MM-DD`. Every other axis a block can be grouped by is a
 * bucket — `month` and `week` (keyed on its Monday, but seven days wide), `year`, `quarter`, and
 * every category-shaped name — and a bucket is a box a bar may claim. So the bar stays everywhere
 * but on `date`, and comes back the moment the reader groups by week or month, because the axis
 * then carries buckets again.
 *
 * WHY THE RENDERER DECIDES AND NOT THE INSPECTOR. Her sentence takes the bar out of a
 * "vormkiezer" this builder does not have: a block is added BY type from the library and never
 * changes its picture afterwards (her §20, `widget-properties-panel.tsx`), so the only free
 * variable is the axis, chosen under `Groeperen per`. Read in that model the rule is "the form
 * follows the axis": a bar block whose axis becomes a loose date is drawn as a line, and is a bar
 * again once it is grouped. No message, no greyed pill — "de keuze is er simpelweg niet" — and a
 * report saved as a bar on a date axis, by hand or by an older build, prints the same way without
 * a migration.
 */
import type { ReportWidgetType } from "@/lib/types";

/** The one dimension that is a point rather than a bucket. */
const LOOSE_DATE_DIMENSION = "date";

/** Whether the key the chart is plotted along carries loose dates rather than buckets. */
export function isLooseDateAxis(xKey: string): boolean {
  return xKey === LOOSE_DATE_DIMENSION;
}

/** The two forms that claim a box. */
const BAR_FORMS: ReadonlySet<ReportWidgetType> = new Set<ReportWidgetType>(["bar", "stacked_bar"]);

/**
 * The form the paper draws for a block of the generic chart family, read off its type AND its
 * axis. Only the two bar forms move, and only onto a loose date; `area` and `line` are themselves.
 */
export function drawnForm(type: ReportWidgetType, xKey: string): "area" | "line" | "bar" {
  if (type === "area") return "area";
  if (type === "line") return "line";
  if (BAR_FORMS.has(type) && isLooseDateAxis(xKey)) return "line";
  return "bar";
}
