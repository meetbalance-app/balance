/**
 * HER F13: THE NOT-MEASURED MARK IS NOT A FIGURE.
 *
 * `—` (U+2014) stands where an amount would, and her rule for it is exact: "in `--c-text-muted`,
 * nooit in de bedragletter en nooit in de inkomsten- of uitgaveninkt" (rang1/formatters.md, F13).
 * `num` IS the amount face — the serif, the weight, the tracking — so a cell that carried it
 * whatever it held set the mark in the one face the rule keeps it out of. Measured on the printed
 * document on 13 September: the statement's three figure cells, the KPI headline, a table's
 * unstamped total and every value in a paper ledger did exactly that.
 *
 * ONE JUDGE, AND IT READS THE TEXT. The mark reaches a cell through the formatters themselves —
 * `formatEur(null)` returns it — and a cell that tests its own input (`amount !== null`) is right
 * only until the next formatter grows a reason to refuse; the ledger never sees anything but the
 * string. The alignment is not decided here: `tabular` and the right edge belong to the column
 * and stay on the cell whatever it prints.
 */
import { NOT_MEASURED } from "@/lib/utils";

/**
 * The face and ink of one printed cell: `num` plus the figure's own ink for a figure; the muted
 * ink, and nothing else, for the mark.
 */
export function figureFace(text: string, ink?: string | false | null): string {
  if (text === NOT_MEASURED) return "text-text-muted";
  return ink ? `num ${ink}` : "num";
}
