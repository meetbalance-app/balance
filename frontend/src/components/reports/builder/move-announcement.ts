/**
 * WHAT A MOVE SAYS OUT LOUD, and her rule is about the WORD ORDER as much as the content
 * (`BOUWERSCHERM.md` §25, T4):
 *
 *   "Elke verplaatsing noemt de bestemming, niet de handeling: *Geldstroom verplaatst naar pagina 2,
 *    positie 1 van 3*. Zonder bestemming moet je alsnog gaan kijken."
 *
 * A shortcut that moves a block silently is a shortcut a screen-reader user cannot use twice: the
 * second press has no way of knowing what the first one did. And "moved" alone is the same
 * sentence for every one of the four directions.
 *
 * PURE, AND MEASURED FROM THE LAYOUT AFTER THE MOVE — not from the direction that was pressed.
 * `cmd-↓` on the last block of page 1 lands on page 2, and a sentence composed from the keystroke
 * would say "down" about a move onto another sheet.
 */
import { paginate, type PaperSize } from "./report-paper";
import type { ReportTemplateConfig } from "@/lib/types";

export interface MoveDestination {
  page: number;
  position: number;
  onPage: number;
}

/** Where a block sits now. `null` when the layout does not hold it, which is not a place. */
export function destinationOf(
  config: ReportTemplateConfig,
  widgetId: string,
  paper: PaperSize = "a4",
): MoveDestination | null {
  const pages = paginate(config.layout as never, paper, config.pages);
  for (const page of pages) {
    const slots = page.rows.flatMap((row: { slots: Array<{ widgetId: string }> }) => row.slots);
    const at = slots.findIndex((slot) => slot.widgetId === widgetId);
    if (at >= 0) {
      return { page: page.number, position: at + 1, onPage: slots.length };
    }
  }
  return null;
}
