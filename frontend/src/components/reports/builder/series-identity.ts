/**
 * Stable colour identity for report-builder series (ADR-0017).
 *
 * The builder coloured by ARRAY INDEX — `CHART_COLORS[index % CHART_COLORS.length]`.
 * Two consequences, both of which end up in a printed PDF:
 *
 * 1. Papier has **four** tones, so any chart with more than four series repeated a
 *    colour. Two different categories, one fill, no way to tell them apart.
 * 2. Colour tracked **rank**, not **entity**. Change the period, or filter one series
 *    out, and every survivor repaints — so two reports of the same data are not
 *    comparable side by side, which is most of what a report is for.
 *
 * Identity is keyed here on a stable **series key** instead: `category_id` when the
 * dataset carries one, otherwise the series label. That covers merchant, account and
 * metric series too, not only categories. Resolution goes through
 * `getCategoryColor` / `getCategoryTexture`, so a known category keeps the same tone
 * and texture it wears everywhere else in the app, and an unknown key gets a stable
 * hashed one.
 *
 * Four tones x three textures is twelve identities. Callers must still cap, because twelve
 * slices is not a readable chart regardless of colour.
 */
import {
  CATEGORY_MUTED_PALETTE,
  CATEGORY_NEUTRAL,
  C,
  getCategoryColor,
  getCategoryTexture,
  type CategoryTexture,
} from "@/lib/colors";

export interface SeriesIdentity {
  color: string;
  texture: CategoryTexture;
}

const TEXTURES: readonly CategoryTexture[] = ["solid", "hatch", "stipple"];

/**
 * The twelve tone x texture combinations, TEXTURE-major: the first four are four
 * different tones, all solid. A chart that needs only a few identities therefore
 * starts with the most separable ones and only reaches for texture once the tones
 * run out.
 */
const COMBINATIONS: readonly SeriesIdentity[] = TEXTURES.flatMap((texture) =>
  CATEGORY_MUTED_PALETTE.map((color) => ({ color, texture })),
);

/** The identity reserved for the "Other" aggregate. Flat neutral, never a tone. */
export const OTHER_IDENTITY: SeriesIdentity = { color: CATEGORY_NEUTRAL, texture: "solid" };

function canonicalIdentity(key: string): SeriesIdentity {
  if (!key.trim()) return OTHER_IDENTITY;
  return { color: getCategoryColor(key), texture: getCategoryTexture(key) };
}

/**
 * Every key claims its canonical slot; a key whose slot is taken is displaced to the
 * first free one in `pool`.
 *
 * Both passes run **lexicographically by key, not by rank**, so re-sorting a chart on a
 * different metric cannot repaint it — the result is a function of the *set* of keys.
 * That set-dependence is the honest limit: drop a series and a displaced one may move
 * back. A finite pool cannot make arbitrary keys globally stable, and pretending
 * otherwise would mean silently drawing two series alike instead.
 */
function assignOverPool<T>(
  keys: readonly string[],
  canonical: (key: string) => T,
  slotOf: (value: T) => string,
  pool: readonly T[],
): Map<string, T> {
  const resolved = new Map<string, T>();
  const taken = new Set<string>();
  const displaced: string[] = [];

  for (const key of Array.from(new Set(keys)).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))) {
    const value = canonical(key);
    if (taken.has(slotOf(value))) {
      displaced.push(key);
      continue;
    }
    taken.add(slotOf(value));
    resolved.set(key, value);
  }

  for (const key of displaced) {
    // More series than slots means the caller did not cap. Fall back to the canonical
    // value: a duplicate still draws, an undefined one renders as a black wedge.
    const value = pool.find((candidate) => !taken.has(slotOf(candidate))) ?? canonical(key);
    taken.add(slotOf(value));
    resolved.set(key, value);
  }

  return resolved;
}

/**
 * Identities for a set of series drawn as large fills — pie and donut slices, where the
 * texture channel reads. Guarantees no two share a tone AND a texture, so twelve series
 * can be told apart.
 */
export function assignSeriesIdentities(keys: readonly string[]): Map<string, SeriesIdentity> {
  return assignOverPool(
    keys,
    canonicalIdentity,
    (identity) => `${identity.color}|${identity.texture}`,
    COMBINATIONS,
  );
}

/**
 * Colours for a set of series drawn WITHOUT the texture channel — metric lines, areas,
 * bar strokes, legend swatches.
 *
 * Deconflicts on colour alone. It has to: a pattern cannot render on a 2px stroke, so
 * two series that differ only in texture are the same series to the eye. That is a real
 * case, not a hypothetical — `assets` and `liabilities` both hash to Pale Sand, and a
 * net-worth widget drew them identically.
 *
 * Only four tones exist, so at most four series separate this way; beyond that a caller
 * must cap or move to a channel that carries more.
 */
export function assignSeriesColors(keys: readonly string[]): Map<string, string> {
  return assignOverPool(
    keys,
    (key) => canonicalIdentity(key).color,
    (color) => color,
    CATEGORY_MUTED_PALETTE,
  );
}

/**
 * The colour for a single series, with NO collision resolution.
 *
 * Only for a series drawn on its own. Anything drawn as a set goes through
 * `assignSeriesColors` or `assignSeriesIdentities` — four tones and a hash collide
 * about one time in four.
 * @internal Test seam (#1560): the test pins what this helper promises, and what it does not.
 */
export function seriesColor(key: string): string {
  return canonicalIdentity(key).color;
}

/**
 * Metrics whose colour carries meaning. Fixed, never reassigned.
 *
 * MOVED HERE FROM `report-print-document.tsx`, and the move is the point rather than a tidy-up:
 * her §20 asks the inspector to show each series with "kleur- en textuurmonster", and a swatch
 * drawn from a second definition of "what colour is this series" is a swatch that can disagree
 * with the chart beside it. One definition, two surfaces.
 */
function semanticMetricColor(metric: string): string | null {
  const key = metric.toLowerCase();
  if (key.includes("expense") || key.includes("actual") || key.includes("debit")) return C.expense;
  if (key.includes("income") || key.includes("credit")) return C.income;
  if (key.includes("net") || key.includes("balance") || key.includes("worth")) return C.accent;
  if (key.includes("count") || key.includes("volume")) return C.muted;
  return null;
}

/**
 * The colour for one metric series, deconflicted against the others in the widget.
 *
 * Non-semantic metrics used to fall through to `CHART_COLORS[index % length]`, which made a
 * metric's colour depend on its position. Keying on the NAME fixes that, but a bare hash still
 * collides: `assets` and `liabilities` both land on Pale Sand, so a net-worth widget drew them
 * identically — as did `budget` and `variance`.
 *
 * Passing the sibling metrics lets the assignment displace one of a colliding pair. Semantic
 * metrics are excluded from that set and cannot be displaced; their colours are semantic tokens,
 * which lie outside the four categorical tones, so a displaced metric can never land on one.
 *
 * Deconfliction is on COLOUR, not on colour+texture: these render as strokes and areas, where a
 * pattern does not read.
 */
export function metricColor(metric: string, siblings: readonly string[] = []): string {
  const semantic = semanticMetricColor(metric);
  if (semantic) return semantic;
  const free = siblings.filter((m) => !semanticMetricColor(m));
  return assignSeriesColors(free.length > 0 ? free : [metric]).get(metric) ?? seriesColor(metric);
}

/**
 * The TEXTURE for one metric series — her §12's second channel, on the one chart family that had
 * none.
 *
 * "Elke reeks heeft naast zijn kleur een textuur — effen, arcering −45°, stippel … zodat een
 * zwart-witprint leesbaar blijft", and her own `Inkomsten vs uitgaven` draws it: the income bar is
 * flat and the expense bar hatched. Ours drew two flat slabs, so the one chart on her sheet that
 * demonstrates the rule was the one place it was ignored — and a mono print of it is two grey bars.
 *
 * BY POSITION within the widget rather than by hash, unlike a category's: these keys are metric
 * names, there are rarely more than three, and all that matters is that two marks standing next to
 * each other differ. The hash is for entities that must keep their identity across periods.
 */
export function metricTexture(metric: string, siblings: readonly string[] = []): CategoryTexture {
  const index = siblings.indexOf(metric);
  return TEXTURES[(index < 0 ? 0 : index) % TEXTURES.length] ?? "solid";
}
