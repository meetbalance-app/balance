import type { FigureTrace } from "@/lib/types";

/**
 * The lines of an open explain panel's sum (`figure-panel-body`), read off the three columns it
 * draws: the sign, the name, the amount. For a test that has to show the lines add up to the figure
 * the screen printed, which a test that only finds the panel open cannot.
 */
export function stepLines(panel: HTMLElement): { label: string; amount: number }[] {
  // The sum's grid comes first and the result's last; a panel with no steps has only the result.
  const grids = [...panel.querySelectorAll<HTMLElement>(":scope > .grid")];
  if (grids.length < 2) return [];
  const cells = [...grids[0]!.children];
  const lines: { label: string; amount: number }[] = [];
  for (let i = 0; i + 2 < cells.length; i += 3) {
    const sign = cells[i]!.textContent === "−" ? -1 : 1;
    lines.push({
      label: cells[i + 1]!.textContent ?? "",
      amount: sign * figureOf(cells[i + 2]!.textContent ?? ""),
    });
  }
  return lines;
}

/** A printed amount as a number, in the test locale's notation (en: `€1,234.50`); the dash is NaN,
 *  never 0. */
export function figureOf(text: string): number {
  const digits = text.replace(/[^\d.]/g, "");
  return digits ? Number(digits) : Number.NaN;
}

/** The board's `total_spent_trace` as `build_board_spent_traced` writes it: one `env_` step per
 *  envelope, `[category_id, stored name, spent]`, summing to the result. */
export function boardSpentTrace(entries: [string, string, number][]): FigureTrace {
  return {
    figure_id: "budget.total_spent",
    result: entries.reduce((sum, [, , spent]) => sum + spent, 0),
    currency: "EUR",
    computed_at: "2026-09-07T12:00:00+02:00",
    spec_version: "budget_spent.v1",
    side: "server",
    steps: entries.map(([id, name, spent]) => ({
      op: `env_${id}`,
      label: name,
      result: spent,
      count: 1,
      currency: "EUR",
      // category-name-ok: a fixture writing what the server sends; the panel resolves it.
      detail: { category_name: name },
    })),
    flags: [],
  };
}

/** The same trace when a currency in the month has no rate (`withheld_for_fx`): no result, one step. */
export const WITHHELD_SPENT_TRACE: FigureTrace = {
  ...boardSpentTrace([]),
  result: null,
  steps: [
    {
      op: "fx_rate_missing",
      label: "No rate from USD into EUR — this figure cannot be converted",
      result: null,
      count: 2,
      currency: "EUR",
      detail: { currencies: "USD" },
    },
  ],
};
