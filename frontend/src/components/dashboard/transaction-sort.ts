import type { CategoryRead } from "@/lib/types";

/** What the category cell prints for a row without a category it can name. */
const NO_CATEGORY = "-";

/** The category the cell never names: it prints "Internal transfer" for a transfer instead. */
const INTERNAL = "cat_internal";

/**
 * THE ORDER THE CATEGORY COLUMN SORTS IN (#1077, F45).
 *
 * The owner's decision of 25 September 2026 is that the column sorts on the text as shown, and
 * that text is this reader's: `categoryNames.<id>` in the screen's language, a child with its
 * parent after a middle dot, "Internal transfer" on a transfer, and "-" on a row with no category
 * it can name — exactly what `transaction-category-cell.tsx` prints. Only the client has those
 * words, so it sends the order and the server sorts the whole filter by it (`category_order`).
 *
 * Every category id comes back once, in the order its label collates in `locale`; `cat_internal`
 * stands where "Internal transfer" falls and the `-` token where the dash does.
 */
export function categorySortOrder(
  categories: readonly CategoryRead[],
  label: (category: CategoryRead) => string,
  internalLabel: string,
  locale: string,
): string[] {
  const collator = new Intl.Collator(locale, { sensitivity: "base", numeric: true });
  const entries = [
    ...categories
      .filter((category) => category.id !== INTERNAL)
      .map((category) => ({ id: category.id, text: label(category) })),
    { id: INTERNAL, text: internalLabel },
    { id: NO_CATEGORY, text: NO_CATEGORY },
  ];
  entries.sort((a, b) => collator.compare(a.text, b.text) || (a.id < b.id ? -1 : 1));
  return entries.map((entry) => entry.id);
}
