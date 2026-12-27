/**
 * Which ink a KPI figure takes — the owner's ruling of 13 September 2026.
 *
 * Income is always green: it only ever goes one way, and the green says so before the digits do.
 * Cashflow takes the colour of its sign — green above zero, the expense tone below it — where it
 * used to inherit the label's ink either way (her markup's `currentColor`, kept until today).
 * Expenses stay as they were: the tile renders money leaving with a minus, so the figure is
 * negative and takes the expense tone.
 *
 * Zero and a withheld figure have no direction and keep the neutral ink: the em-dash is not a
 * negative number, and € 0 is not income. The sign rule holds throughout — colour never carries
 * the direction alone; the minus glyph on a negative figure and the tile's own label do.
 */
export type KpiTone = "income" | "expense" | "savings";

export function figureTone(tone: KpiTone, value: number | null | undefined): string {
  if (value == null || value === 0) return "text-text-primary";
  if (value < 0) return "text-expense";
  return tone === "expense" ? "text-text-primary" : "text-income";
}
