/**
 * A resolved category name that is still shaped like a key is not a name.
 *
 * WHERE THE KEY COMES FROM. `useCategoryName(id, fallback)` falls back to the server's field when
 * the glossary has no entry for an id — and two endpoints fill that field with the IDENTIFIER
 * ITSELF when the `categories` row is gone: `/dashboard/categories` builds
 * `cat.name if cat else (… else category_id)`, and `/multi-category-trend` does
 * `cat_meta.get(cid, (cid, None))`. So `cat_shopping` reached a reader as though it were a word.
 * A reader may meet a category with no name; they may not meet a schema key.
 *
 * DELIBERATELY NARROW. It matches the `cat_`-prefixed shape this app generates, not every string
 * with an underscore, because a real category may well be called "Eten_en_drinken".
 *
 * WHY IT LIVES HERE. It began as a private const in `category-trend-card.tsx`, and the moment a
 * second and third surface needed the same rule — the cashflow waterfall's axis and the phone's
 * category cards — copying it would have made three definitions of one decision. That is the shape
 * this repository keeps having to clean up, so it moved before the second copy existed rather than
 * after the third.
 *
 * `lib/` and not a component, so a plain module can use it too, and so no consumer has to sit on
 * the frontend-money STOP list to reach it.
 * @internal Test seam (#1560): the test pins what counts as an id.
 */
export const LOOKS_LIKE_AN_ID = /^cat_[a-z0-9_]+$/;

/**
 * The name to draw: what the resolver returned, unless that is still an identifier.
 *
 * Takes `t` rather than a finished string so every caller uses the same key, and a locale that
 * changes the word changes it everywhere at once.
 */
export function displayCategoryName(resolved: string, t: (key: string) => string): string {
  return LOOKS_LIKE_AN_ID.test(resolved) ? t("common.unknown") : resolved;
}
