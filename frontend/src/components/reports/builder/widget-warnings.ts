/**
 * A planner warning belongs to the block it is about.
 *
 * The planner answers per widget and reports per widget: when it cannot scope a datasource, or the
 * datasource is not implemented, it returns an EMPTY dataset for that block and a line saying why,
 * ending in `(widget_id=…)`. Both lines are written in `report_planner.py`, and both mean the same
 * thing to a reader: this block drew nothing, and here is the reason.
 *
 * WHERE THEY USED TO GO. Into one warn box above the document — so a reader saw an empty block in
 * one place and its reason in another, and had to match them by eye through a widget id they never
 * see. The designer ruled on 28 August that the reason belongs ON the block, in the shape the
 * overflow line already has: "er is niets anders in het blok om bij te zetten", so it takes the
 * chart's place rather than sitting beside it.
 *
 * A warning with no `(widget_id=…)` is not forced onto a block. It stays where warnings without an
 * owner have always gone, and `unattributed` is how the caller finds them — silently dropping the
 * ones that do not parse is how a caveat disappears.
 */

/** `(widget_id=w1)`, at the end, which is how `report_planner.py` writes it. */
const OWNER = /\s*\(widget_id=([^)]+)\)\s*$/;

/** widget id -> the reason that block is empty, with the id stripped out of the sentence. */
export function warningsByWidget(warnings: readonly string[]): Map<string, string> {
  const owned = new Map<string, string>();
  for (const warning of warnings) {
    const match = OWNER.exec(warning);
    if (!match) continue;
    const id = match[1]!.trim();
    if (!id) continue;
    const reason = warning.replace(OWNER, "").trim();
    if (!reason) continue;
    /* TWO WARNINGS FOR ONE BLOCK KEEP BOTH, joined. A block can only be empty for one reason at a
       time today, but dropping the second silently is the shape this file exists to avoid. */
    const existing = owned.get(id);
    owned.set(id, existing ? `${existing} · ${reason}` : reason);
  }
  return owned;
}

/** The warnings that name no block, in the order they arrived. */
export function unattributedWarnings(warnings: readonly string[]): string[] {
  return warnings.filter((warning) => !OWNER.test(warning));
}
