"use client";

/**
 * The texture channel for categorical fills (ADR-0017).
 *
 * Papier has four tones. Combined with three textures that is twelve stable
 * identities, without adding a fifth hue — which is what kept the palette chalky.
 * Texture is also the one channel that survives greyscale printing outright.
 *
 * GRACEFUL DEGRADATION is the rule: use these on donuts, pies and other large
 * fills where hatching reads. On thin bars, sparklines and small marks, fall back
 * to tone alone plus a direct label — a pattern on a 3px bar is noise, not
 * information.
 */
import { getCategoryTexture, type CategoryTexture } from "@/lib/colors";

export interface TextureEntry {
  /** Category id — the same key `getCategoryTexture` hashes on. */
  id: string;
  /** The tone this category resolved to. */
  color: string;
  /**
   * Overrides the canonical texture. For callers that resolve identity themselves
   * and may DISPLACE a series off its canonical slot to avoid a collision (see
   * `reports/builder/series-identity.ts`). Omit to use the canonical texture.
   */
  texture?: CategoryTexture;
}

/** Deterministic, DOM-safe suffix so several charts can coexist on one page. */
function slug(id: string): string {
  return id.replace(/[^a-zA-Z0-9_-]/g, "_");
}

/**
 * Pattern geometry — the single source for what the patterns below emit AND for what
 * `check-palette.mjs` measures.
 *
 * A pattern is part tone and part GROUND, so a textured mark does not render its own
 * tone: it composites toward the surface. `coverage` is the area-weighted fraction of
 * tone in the result, so the rendered colour is `mix(tone, ground, coverage)` — which
 * is all the gate needs to compute what a reader actually sees.
 *
 * Kept here rather than in the gate because a second copy is a mirror waiting to
 * drift, and this one would drift silently: nothing about a wrong coverage number
 * looks wrong. `category-texture.test.tsx` asserts these against the emitted geometry.
 */
const TILE = 5;
const HATCH_STROKE = 1.7;
const HATCH_BASE_ALPHA = 0.34;
const STIPPLE_RADIUS = 1.2;
const STIPPLE_BASE_ALPHA = 0.22;

/**
 * Render into an SVG `<defs>`. Emits one pattern per entry that needs one;
 * solid-textured categories emit nothing and are painted with their tone.
 */
export function CategoryTextureDefs({
  idPrefix,
  entries,
}: {
  idPrefix: string;
  entries: readonly TextureEntry[];
}) {
  const seen = new Set<string>();
  return (
    <>
      {entries.map((e) => {
        const texture = e.texture ?? getCategoryTexture(e.id);
        if (texture === "solid") return null;
        const key = `${idPrefix}-${slug(e.id)}`;
        if (seen.has(key)) return null;
        seen.add(key);
        return texture === "hatch" ? (
          <pattern
            key={key}
            id={key}
            width={TILE}
            height={TILE}
            patternUnits="userSpaceOnUse"
            patternTransform="rotate(45)"
          >
            <rect width={TILE} height={TILE} fill={e.color} opacity={HATCH_BASE_ALPHA} />
            <line x1="0" y1="0" x2="0" y2={TILE} stroke={e.color} strokeWidth={HATCH_STROKE} />
          </pattern>
        ) : (
          <pattern key={key} id={key} width={TILE} height={TILE} patternUnits="userSpaceOnUse">
            <rect width={TILE} height={TILE} fill={e.color} opacity={STIPPLE_BASE_ALPHA} />
            <circle cx={TILE / 2} cy={TILE / 2} r={STIPPLE_RADIUS} fill={e.color} />
          </pattern>
        );
      })}
    </>
  );
}

/**
 * The fill for one category: a `url(#…)` pattern reference when it carries a
 * texture, otherwise the tone itself. Pair with `CategoryTextureDefs` using the
 * same `idPrefix` — and the same `texture`, or the reference points at a pattern
 * that was never emitted.
 */
export function categoryFill(
  idPrefix: string,
  categoryId: string,
  color: string,
  texture?: CategoryTexture,
): string {
  return (texture ?? getCategoryTexture(categoryId)) === "solid"
    ? color
    : `url(#${idPrefix}-${slug(categoryId)})`;
}

/**
 * The legend chip for a category, painted the SAME way as its mark.
 *
 * A legend drawn with the flat tone beside a mark drawn with a pattern is not a
 * key — a pattern is mostly ground, so the mark renders lighter than its own chip
 * by more than a whole rung of the ladder. Measured on Papier: a stippled `--c3`
 * wedge renders `#ded2be`, which is ΔE 1.2 from the `--c4` chip and 21.8 from its
 * own. Six of the twelve tone x texture combinations landed nearer a NEIGHBOUR's
 * chip than their own, in every candidate palette equally — so it was never a
 * palette problem and a new palette would not have fixed it.
 *
 * Painting the chip through the same `categoryFill` fixes it at the source: chip
 * and mark composite to the same mean because they are the same pattern. That
 * holds even at sizes too small for the hatching to resolve as a pattern, which is
 * the case that matters — the chip is 8-12px.
 *
 * Pass the same `texture` the mark used. Callers that may DISPLACE a series off its
 * canonical slot must pass it explicitly, or the chip keys to a texture the mark
 * never drew.
 */
export function CategorySwatch({
  idPrefix,
  id,
  color,
  texture,
  size = 12,
  radius = 2,
  stroke,
  strokeWidth = 0.75,
  className,
}: {
  idPrefix: string;
  id: string;
  color: string;
  texture?: CategoryTexture;
  size?: number;
  /** Corner radius. Pass `size / 2` for a dot. */
  radius?: number;
  /** Outline, for call sites whose mark carries one. Omit to match an unstroked mark. */
  stroke?: string;
  strokeWidth?: number;
  className?: string;
}) {
  const resolved = texture ?? getCategoryTexture(id);
  const inset = stroke ? strokeWidth / 2 : 0;
  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <CategoryTextureDefs idPrefix={idPrefix} entries={[{ id, color, texture: resolved }]} />
      </defs>
      <rect
        x={inset}
        y={inset}
        width={size - inset * 2}
        height={size - inset * 2}
        rx={radius}
        ry={radius}
        fill={categoryFill(idPrefix, id, color, resolved)}
        {...(stroke ? { stroke, strokeWidth } : {})}
      />
    </svg>
  );
}
