/**
 * A category's FAMILY — the one colour it carries beside its name.
 *
 * Her zending of 14 September 2026: ten families, ten tokens (`--cat-*`, globals.css), and one
 * rule — a child inherits its parent's. Since her answer B4 of 24 September two more families
 * share those ten tokens (Kinderen and Huisdieren, below): a family and its tint are two things. So the family of a category is the family of its parent
 * when it has one, and its own otherwise; the tree is one level deep by the server's rule, so
 * that is one hop, not a walk. The table below maps every SEEDED id to a family; a user-made
 * category reaches a family only through the seeded head it sits under. A user-made head has no
 * family and draws the neutral, which is her rule ("geen categorie, geen kleur" — an eleventh
 * colour does not exist until her table grows) and a question put to her.
 *
 * The tree wins over the table. `cat_subscriptions` is Vaste lasten on a fresh install and in
 * the demo, which seeds the shipped tree (#1293); moved under Vrije tijd, it draws Vrije tijd,
 * because the parent decides. The table only answers for an id that stands on its own.
 *
 * This is a second colour channel, not a replacement for `getCategoryColor`: the "Papier" ladder
 * (`lib/colors.ts`, ADR-0017) keeps every shape WITHOUT a name beside it — a wedge, a stacked
 * bar, a legend that keys to one. These tokens go only where a category already carried a colour
 * next to its own name, which is why the resolver hands back CSS, never a hex: the token flips
 * with the theme on its own, and no mirror can drift.
 */

type CategoryFamily =
  | "wonen"
  | "vast"
  | "bood"
  | "eten"
  | "shop"
  | "vrij"
  | "vervoer"
  | "gezond"
  | "inkomen"
  | "sparen"
  | "kinderen"
  | "huisdieren";

/**
 * The token each family draws. Her ten families each have their own; Kinderen and Huisdieren are
 * families of their own that take an existing tint, by her rule of 24 September 2026 (answer B4):
 * the least-used of the ten, ties broken by the largest ΔE from the families directly above and
 * below. Counted per family, as her rule of 22 September was applied, all ten tie at one, so ΔE
 * decides alone. The tree is the one Settings shows — heads by their Dutch name, a head without a
 * family skipped — and "farthest" is the larger of the two nearest distances (OKLab ×100, the
 * palette check's own ΔE): Kinderen sits between Inkomsten and Shoppen and takes Vrije tijd's tint
 * (14.6 light, 11.8 dark); Huisdieren, between Gezondheid and Inkomsten, takes Eten & drinken's
 * (16.9 light, 12.5 dark). Both themes pick the same pair. Reuse is allowed: the name carries the
 * identity, since a family colour only ever stands beside its name (her R2).
 */
const TINT: Readonly<Record<CategoryFamily, string>> = {
  wonen: "wonen",
  vast: "vast",
  bood: "bood",
  eten: "eten",
  shop: "shop",
  vrij: "vrij",
  vervoer: "vervoer",
  gezond: "gezond",
  inkomen: "inkomen",
  sparen: "sparen",
  kinderen: "vrij",
  huisdieren: "eten",
};

/**
 * Every seeded id, by the family of the head it is seeded under (the taxonomy migration
 * `d7fc455d329a`, reshaped by #1301 into `backend/app/data/shipped_categories.py`) — her table,
 * filled in from the tree as she asked.
 *
 * One shipped head is deliberately absent and neutral: `cat_cash` (Geldopname), by her ruling of
 * 19 September. `cat_childcare` sits under Kinderen since #1301 and takes Kinderen's family, so it
 * lost the "vast" it had while it hung under Vaste lasten; the tree wins over the table (above).
 */
const FAMILY_BY_ID: Readonly<Record<string, CategoryFamily>> = {
  cat_wonen: "wonen",
  cat_home: "wonen",
  cat_housing: "wonen",
  cat_energy: "wonen",
  cat_renovation: "wonen",
  cat_construction_deposit: "wonen",
  cat_fixed_costs: "vast",
  cat_insurance: "vast",
  cat_telecom: "vast",
  cat_subscriptions: "vast",
  cat_other_fixed_costs: "vast",
  cat_tax: "vast",
  cat_loans: "vast",
  cat_charity: "vast",
  cat_groceries: "bood",
  cat_dining: "eten",
  cat_shopping: "shop",
  cat_clothing: "shop",
  cat_gifts: "shop",
  cat_entertainment: "vrij",
  cat_travel: "vrij",
  cat_sport: "vrij",
  cat_other_entertainment: "vrij",
  cat_education: "vrij",
  cat_transport: "vervoer",
  cat_health: "gezond",
  cat_personal_care: "gezond",
  cat_income: "inkomen",
  cat_salary: "inkomen",
  cat_income_other: "inkomen",
  cat_income_oneoff: "inkomen",
  cat_savings: "sparen",
  cat_children: "kinderen",
  cat_childcare: "kinderen",
  cat_pets: "huisdieren",
  // AN AMERICAN INSTALLATION'S OWN (#1798), by her table of 1 October 2026 (#1884): each takes its
  // family's token, none a colour of its own. The two transfer ids are not a family: see the mark.
  cat_card_fees: "vast",
  cat_car_payment: "vast",
  cat_student_loan: "vast",
  cat_sales_tax: "vast",
  cat_property_tax: "wonen",
  cat_tips: "eten",
  cat_retirement: "sparen",
  cat_hsa: "sparen",
};

/** The moves between the reader's own money that the matcher could not pair (#1798), and the card
 *  payment under them: `--c-transfer`, like an internal transfer (her table of 1 October, #1884). */
const TRANSFER_IDS: ReadonlySet<string> = new Set([
  "cat_internal",
  "cat_transfers",
  "cat_card_payment",
]);

type CategoryLike = { id: string; parent_id?: string | null };

/** The family a category draws, or `null` for one that has none (Overig, Uncategorised, a
 *  user-made head, Geldopname). An internal transfer is not a family either — see the mark.
 *  @internal Test seam (#1560): the test pins the family of each seeded id. */
export function categoryFamily(category: CategoryLike | null | undefined): CategoryFamily | null {
  if (!category) return null;
  return FAMILY_BY_ID[category.parent_id ?? category.id] ?? null;
}

/**
 * The colour a MARK beside a category's name takes — a CSS colour, so it follows the theme.
 *
 * Her two standing tokens are kept by name: an internal transfer is `--c-transfer` and anything
 * without a family is `--c-neutral`. Both existed before the families and neither moved.
 */
export function categoryMarkColor(category: CategoryLike | null | undefined): string {
  if (category && (TRANSFER_IDS.has(category.id) || TRANSFER_IDS.has(category.parent_id ?? ""))) {
    return "rgb(var(--c-transfer))";
  }
  const family = categoryFamily(category);
  return family ? `rgb(var(--cat-${TINT[family]}))` : "rgb(var(--c-neutral))";
}

/**
 * Geldstroom's STEM under a head of `mark`: the token mixed with 35% `--c-bg-surface`, her
 * words — "zodat de kop het punt blijft". In sRGB, as her drawing computed it; `color-mix` is
 * what lets the mix follow the theme instead of being written twice.
 */
export function categoryStemColor(mark: string): string {
  return `color-mix(in srgb, ${mark} 65%, rgb(var(--c-bg-surface)))`;
}
