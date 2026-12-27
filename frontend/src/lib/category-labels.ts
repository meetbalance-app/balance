import type { CategoryRead } from "@/lib/types";

/**
 * THE SYSTEM BUCKETS, named once.
 *
 * `cat_uncategorized` is where a transaction sits before anyone has decided, and
 * `cat_internal` is what the transfer matcher concludes — marking something an internal
 * transfer is its own flag on the transaction (`is_internal_transfer`), not a category
 * somebody picks. Neither is a DESTINATION: assigning to not-yet-assigned is not an action,
 * and choosing the conclusion of a match is not how that conclusion is reached.
 *
 * They stay perfectly valid as things to LOOK AT — a filter reading "Niet gecategoriseerd" is
 * the whole point of the categorisation screen. Destination and filter are different questions,
 * which is why the exclusion is applied where a category is CHOSEN and not in the data.
 *
 * Written out five times across five components before this, each with its own literal pair,
 * and the picker every one of those screens now opens was the copy that did not have it.
 */
export const SYSTEM_CATEGORY_IDS = ["cat_uncategorized", "cat_internal"] as const;

/**
 * THE CHOSEN CATEGORIES, COUNTED PER FAMILY — her answer C7 of 25 September 2026: "De knop telt per
 * familie: een hele familie is één", and the labels under the transaction list merge the same way.
 *
 * A parent chosen together with every child it has is ONE entry, headed by the parent and carrying
 * every chosen id of the family, so taking the entry away takes the family away. Anything else — a
 * child on its own, a parent with part of its family — is an entry of its own. In the order they
 * were chosen; an id this list does not hold is no entry.
 */
export function chosenByFamily<C extends Pick<CategoryRead, "id" | "parent_id" | "is_archived">>(
  chosen: readonly string[],
  categories: readonly C[],
): { head: C; ids: string[] }[] {
  const picked = new Set(chosen);
  const whole = new Set(
    chosen.filter((id) => {
      const kids = categories.filter((c) => c.parent_id === id && !c.is_archived);
      return kids.length > 0 && kids.every((kid) => picked.has(kid.id));
    }),
  );
  const out: { head: C; ids: string[] }[] = [];
  for (const id of picked) {
    const head = categories.find((c) => c.id === id);
    if (!head || (head.parent_id && whole.has(head.parent_id))) continue;
    const family = categories.filter((c) => c.parent_id === id && picked.has(c.id));
    out.push({ head, ids: whole.has(id) ? [id, ...family.map((c) => c.id)] : [id] });
  }
  return out;
}

type CategoryLike = Pick<CategoryRead, "id" | "name" | "parent_id">;
type CategoryNameResolver = (id: string, fallback: string) => string;

/** The two halves, still needed by the formatter below — no longer exported: its one outside
 *  caller was the hand-rolled category dropdown that the shared picker replaced, and that picker
 *  splits the parent off itself. */
function getCategoryLabelParts(
  category: CategoryLike,
  categoryById: ReadonlyMap<string, Pick<CategoryRead, "id" | "name">>,
  resolveName: CategoryNameResolver,
): { label: string; parentLabel: string | null } {
  const label = resolveName(category.id, category.name);
  if (!category.parent_id) return { label, parentLabel: null };
  const parent = categoryById.get(category.parent_id);
  return { label, parentLabel: parent ? resolveName(parent.id, parent.name) : category.parent_id };
}

export function formatCategoryLabelWithParent(
  category: CategoryLike,
  categoryById: ReadonlyMap<string, Pick<CategoryRead, "id" | "name">>,
  resolveName: CategoryNameResolver,
): string {
  const { label, parentLabel } = getCategoryLabelParts(category, categoryById, resolveName);
  if (!parentLabel) return label;
  // A MIDDLE DOT, not a hyphen. The delivered dashboard sets these two apart with `·`, and a
  // hyphen between two category names reads as one hyphenated name — "Telefoon en internet -
  // Vaste kosten" looks like a compound where "Telefoon en internet · Vaste kosten" reads as a
  // child under its parent.
  return `${label} \u00B7 ${parentLabel}`;
}
