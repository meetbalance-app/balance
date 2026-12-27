/**
 * Canonical color tokens — single source of truth for raw color values used where
 * a Tailwind class can't reach (SVG fills, Recharts, canvas).
 *
 * These mirror the theme tokens in globals.css / tailwind.config.js. Use Tailwind
 * semantic classes (text-income, bg-expense-soft, cat-1, …) wherever possible; only
 * reach for these constants for raw hex values.
 *
 * `danger` is deliberately NOT `expense` (ADR-0017): an error state must never
 * render as an ordinary outgoing amount. Keep them distinct in both palettes.
 *
 * TWO PALETTES: the **Linnen** light theme (sage/teal/blue family) and the **Cognac
 * Noir** dark theme (one warm amber family — savings = accent). The bare `C`,
 * `CATEGORICAL`, `getCategoryColor`, … exports are the LIGHT palette (kept for SSR,
 * the report/PDF surface which renders light, and settings). Chart components that
 * must follow the active theme call `useChartColors()` (see hooks/use-chart-colors.ts),
 * which returns the same shapes resolved for light OR dark so dark-mode charts render
 * in the Cognac family instead of the cold Linnen hexes.
 */

/** The fields of a raw color palette. Light and dark provide one each. */
interface RawPalette {
  bgBase: string;
  /** PWA / browser status-bar band. Surface, never a semantic accent. */
  statusbar: string;
  surface: string;
  income: string;
  incomeSoftBright: string;
  /** The third income green (`--c-income-3`), her step of 19 September 2026; the map marker's fill. */
  income3: string;
  expense: string;
  expenseSoftBright: string;
  transfer: string;
  accent: string;
  warn: string;
  warnStrong: string;
  danger: string;
  muted: string;
  subtle: string;
  border: string;
  borderStrong: string;
  borderSoft: string;
  logoDot: string;
  /** Soft tick colour for compact chart axes. */
  axisTick: string;
  /** Text roles. Needed by surfaces that cannot read CSS custom properties — the PDF
   *  finisher injects plain CSS into a headless page, so it interpolates these. */
  textPrimary: string;
  textSecondary: string;
  /** The wordmark's own two tones plus the tan dot. Same in both themes. */
  brandInk: string;
  brandCream: string;
  /** One stable colour per category, index-addressed by CATEGORY_COLOR_BY_ID. */
  categorical: readonly string[];
  /** Category dot/neutral when nothing else matches. */
  categoricalNeutral: string;
  /**
   * Budget-bar status fills. There is no `budOver` field: --bud-over is literally
   * `var(--c-expense)` in the CSS, and the handoff is explicit that the value must not be
   * repeated here — the two had already drifted apart once when it was.
   */
  budOk: string;
  budNear: string;
  /**
   * The spend heat ramp, --h1 (quietest) .. --h5. Five steps, not a generated alpha scale:
   * the ramp is delivered as measured values and an alpha ramp over the accent would drift
   * the moment the accent moves, and composite differently on every surface it sits on.
   */
  heat: readonly string[];
}

/** Linnen (light). */
const LIGHT: RawPalette = {
  bgBase: "#f3f0ec",
  statusbar: "#f3f0ec",
  surface: "#f8f5f1",
  income: "#1f5540",
  incomeSoftBright: "#7a9472",
  income3: "#6b8f76",
  expense: "#a54d3e",
  expenseSoftBright: "#cda197",
  transfer: "#6b6357",
  accent: "#241e16",
  warn: "#9f7c16",
  warnStrong: "#c89a55",
  danger: "#7a2a1e",
  muted: "#6e6355",
  subtle: "#8c8175",
  border: "#e1ded6",
  borderStrong: "#cfcbc1",
  borderSoft: "#ece9e3",
  logoDot: "#b1a07f",
  axisTick: "rgb(188 180 164 / 0.85)",
  textPrimary: "#241e16",
  textSecondary: "#574e42",
  brandInk: "#2a241b",
  brandCream: "#ece4d3",
  // "Papier" — FOUR slots, ordered by LIGHTNESS (ADR-0017). Mirrors --c1..--c4.
  // Chosen from a paint card, then measured. Mean chroma 0.039 — deliberately
  // below the dataviz floor; see the documented exception in check-palette.mjs.
  categorical: [
    "#2b3a31", // c1 Ink Green    L0.332
    "#5c6b5c", // c2 Sage Deep    L0.511
    "#a88c5c", // c3 Muted Ochre  L0.655
    "#d8cfbc", // c4 Pale Sand    L0.857
  ],
  categoricalNeutral: "#928c80",
  // "On track" carries --c1's VALUE by measurement, not by taste: only that green keeps its
  // distance from the red under protanopia (13.7). Every mid-green tested falls to 4.6-5.2,
  // where lightness carries the difference rather than hue. It is its own token all the same —
  // a ladder slot must not hold a semantic role, or the status changes when the ladder moves.
  budOk: "#998c76",
  budNear: "#9e8253",
  // --h1..--h5. A day with no spend is real data and keeps h1; MISSING data gets no fill
  // at all (see spend-pulse), so nothing here stands for "unknown".
  heat: ["#ebe7df", "#d5cab6", "#bcb09a", "#998c76", "#6e6355"],
};

/** Middernacht (dark) — a COOL slate family. Values mirror the `.dark` `--c-*`
 *  / `--c1..--c4` tokens in globals.css so charts match the rest of the theme.
 *  Replaced Cognac Noir (warm amber) with the v3.2 handoff; comments below that
 *  still described amber tones were wrong within one palette swap, which is why
 *  they now name the ROLE rather than the hue. */
const DARK: RawPalette = {
  bgBase: "#0f1216",
  statusbar: "#0f1216",
  surface: "#151a20", // = the dark --card; the waterfall break-zigzag erases against this
  income: "#84a992", // sage
  incomeSoftBright: "#cdb87e",
  income3: "#607d6f", // her dark step of 20 September, 3.40:1 on the card, fill only — see globals.css
  expense: "#c87a6c", // muted clay
  expenseSoftBright: "#dca488",
  transfer: "#a39c8d",
  accent: "#dcd8cc",
  warn: "#d5a855",
  warnStrong: "#d6a85c",
  danger: "#b44334",
  muted: "#968d7e",
  subtle: "#6e6759",
  border: "#242c35",
  borderStrong: "#313b47",
  borderSoft: "#1e252d",
  logoDot: "#b1a07f",
  axisTick: "rgb(154 140 116 / 0.8)",
  textPrimary: "#dcd8cc",
  textSecondary: "#a39c8d",
  brandInk: "#2b271e",
  brandCream: "#ece4d3",
  // Four slots, same ladder method, Cognac warm family. PROVISIONAL — the dark
  // theme is being redesigned; these are scoped to correctness, not aesthetics.
  categorical: [
    "#414c5b", // c1 deep green anchor L0.405 H150
    "#a06b54", // c2 mid sage          L0.575 H145
    "#c2a76e", // c3 ochre             L0.710 H 78
    "#ccd5e3", // c4 pale linen        L0.855 H 86
  ],
  categoricalNeutral: "#7a828b",
  budOk: "#7e7668",
  budNear: "#93855f",
  heat: ["#1e1c18", "#33302a", "#4e4941", "#6e6759", "#968d7e"],
};

/**
 * Convert a hex color to an rgba() string with the provided alpha.
 * Falls back to the original color string when input is not a 3/6-digit hex.
 */
export function withAlpha(color: string, alpha: number): string {
  const hex = color.trim().replace("#", "");
  const fullHex =
    hex.length === 3
      ? hex
          .split("")
          .map((ch) => ch + ch)
          .join("")
      : hex;

  if (!/^[0-9a-fA-F]{6}$/.test(fullHex)) return color;

  const r = Number.parseInt(fullHex.slice(0, 2), 16);
  const g = Number.parseInt(fullHex.slice(2, 4), 16);
  const b = Number.parseInt(fullHex.slice(4, 6), 16);
  const a = Math.max(0, Math.min(1, alpha));

  return `rgba(${r}, ${g}, ${b}, ${a})`;
}

/** Semantic colour bag (the `C.*` shape), derived from a raw palette. */
type ColorBag = {
  bgBase: string;
  statusbar: string;
  surface: string;
  income: string;
  incomeSoftBright: string;
  income3: string;
  expense: string;
  expenseSoftBright: string;
  transfer: string;
  accent: string;
  warn: string;
  warnStrong: string;
  danger: string;
  muted: string;
  subtle: string;
  border: string;
  borderStrong: string;
  borderSoft: string;
  logoDot: string;
  textPrimary: string;
  textSecondary: string;
  brandInk: string;
  brandCream: string;
};

function colorBag(p: RawPalette): ColorBag {
  return {
    bgBase: p.bgBase,
    statusbar: p.statusbar,
    surface: p.surface,
    income: p.income,
    incomeSoftBright: p.incomeSoftBright,
    income3: p.income3,
    expense: p.expense,
    expenseSoftBright: p.expenseSoftBright,
    transfer: p.transfer,
    accent: p.accent,
    warn: p.warn,
    warnStrong: p.warnStrong,
    danger: p.danger,
    muted: p.muted,
    subtle: p.subtle,
    border: p.border,
    borderStrong: p.borderStrong,
    borderSoft: p.borderSoft,
    logoDot: p.logoDot,
    textPrimary: p.textPrimary,
    textSecondary: p.textSecondary,
    brandInk: p.brandInk,
    brandCream: p.brandCream,
  };
}

function _stablePaletteIndex(seed: string, size: number): number {
  let hash = 0;
  for (let i = 0; i < seed.length; i += 1) {
    hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
  }
  return hash % size;
}

/** Category → palette-index map (semantic assignment shared by both themes; the
 *  actual hue comes from whichever palette is active). */
const CATEGORY_INDEX_BY_ID: Record<
  string,
  | { kind: "cat"; i: number; tex: CategoryTexture }
  | { kind: "sem"; key: keyof ColorBag; tex: CategoryTexture }
> = {
  // Generated, then frozen — see docs/rules/design-system.md. Every category
  // carries an explicit (tone, texture) pair rather than inheriting its parent's
  // tone, which is what made eight fixed-cost categories render identically.
  //
  // Guaranteed by construction and asserted in tests:
  //   - the 8 spend TOP-LEVELS occupy 8 distinct combinations (the dashboard donut)
  //   - SIBLINGS under one parent are pairwise distinct, and differ from the parent
  //   - all 12 combinations are in use, 2-3 categories each; a 4th only where a family needs it
  // 26 categories over 12 combinations means cross-FAMILY sharing is unavoidable;
  // that is fine, because those never appear as siblings and direct labelling
  // carries identity beyond the twelve.
  cat_construction_deposit: { kind: "cat", i: 0, tex: "hatch" },
  cat_clothing: { kind: "cat", i: 0, tex: "solid" },
  cat_dining: { kind: "cat", i: 0, tex: "hatch" },
  cat_education: { kind: "cat", i: 0, tex: "solid" },
  cat_energy: { kind: "cat", i: 0, tex: "stipple" },
  cat_entertainment: { kind: "cat", i: 3, tex: "hatch" },
  cat_fixed_costs: { kind: "cat", i: 1, tex: "solid" },
  cat_groceries: { kind: "cat", i: 2, tex: "solid" },
  cat_health: { kind: "cat", i: 2, tex: "hatch" },
  cat_home: { kind: "cat", i: 1, tex: "solid" },
  cat_housing: { kind: "cat", i: 1, tex: "hatch" },
  cat_insurance: { kind: "cat", i: 1, tex: "hatch" },
  cat_loans: { kind: "cat", i: 1, tex: "stipple" },
  cat_other_entertainment: { kind: "cat", i: 0, tex: "hatch" },
  cat_other_fixed_costs: { kind: "cat", i: 2, tex: "solid" },
  cat_personal_care: { kind: "cat", i: 3, tex: "stipple" },
  // Pets and childcare (21 September 2026): a fixed tone each, so neither falls to the hash.
  cat_pets: { kind: "cat", i: 2, tex: "hatch" },
  cat_childcare: { kind: "cat", i: 1, tex: "stipple" },
  cat_gifts: { kind: "cat", i: 3, tex: "stipple" },
  cat_charity: { kind: "cat", i: 0, tex: "stipple" },
  // KINDEREN'S TONE, by her five-step rule of 22 September 2026 (see category_palette.py for the
  // walk and for the one constraint — the three-per-pair ceiling — that settles the tie).
  cat_children: { kind: "cat", i: 2, tex: "stipple" },
  cat_shopping: { kind: "cat", i: 1, tex: "hatch" },
  cat_sport: { kind: "cat", i: 0, tex: "stipple" },
  cat_subscriptions: { kind: "cat", i: 2, tex: "stipple" },
  cat_tax: { kind: "cat", i: 3, tex: "solid" },
  cat_telecom: { kind: "cat", i: 3, tex: "hatch" },
  cat_transport: { kind: "cat", i: 3, tex: "solid" },
  cat_travel: { kind: "cat", i: 1, tex: "solid" },
  cat_renovation: { kind: "cat", i: 1, tex: "stipple" },
  cat_wonen: { kind: "cat", i: 0, tex: "solid" },
  cat_income_oneoff: { kind: "sem", key: "incomeSoftBright", tex: "solid" },
  cat_cash: { kind: "sem", key: "subtle", tex: "hatch" },
  cat_income: { kind: "sem", key: "income", tex: "solid" },
  cat_income_other: { kind: "sem", key: "income", tex: "stipple" },
  cat_internal: { kind: "sem", key: "transfer", tex: "solid" },
  // PROVISIONAL — pending the designer's answer. "Savings & Investments" is the one CATEGORY
  // drawn in a semantic INTERACTION colour. That was wrong before v4.0 and is merely visible
  // now that --c-accent is ink. Her model ("the four tones are ranks, not names") does not fit
  // this map, which requires every seeded category to hold a fixed tone; picking one here would
  // be answering that question by hand. Left as it shipped so the choice stays hers.
  cat_savings: { kind: "sem", key: "accent", tex: "solid" },
  cat_salary: { kind: "sem", key: "income", tex: "hatch" },
  cat_uncategorized: { kind: "sem", key: "subtle", tex: "solid" },
  // THE AMERICAN ROWS (#2132), her rule of 5 October 2026 — the walk and each pair's rank are in
  // category_palette.py and docs/rules/design-system.md; the palette test holds the two in step.
  cat_transfers: { kind: "sem", key: "transfer", tex: "hatch" },
  cat_card_payment: { kind: "sem", key: "transfer", tex: "stipple" },
  cat_card_fees: { kind: "cat", i: 2, tex: "hatch" },
  cat_car_payment: { kind: "cat", i: 3, tex: "stipple" },
  cat_student_loan: { kind: "cat", i: 0, tex: "solid" },
  cat_sales_tax: { kind: "cat", i: 0, tex: "hatch" },
  cat_property_tax: { kind: "cat", i: 3, tex: "solid" },
  cat_tips: { kind: "cat", i: 3, tex: "hatch" },
  cat_retirement: { kind: "sem", key: "accent", tex: "hatch" },
  cat_hsa: { kind: "sem", key: "accent", tex: "stipple" },
};

/** The texture channel. Combined with the four tones this yields 12 stable
 *  identities without adding a hue. */
export type CategoryTexture = "solid" | "hatch" | "stipple";

const TEXTURES: readonly CategoryTexture[] = ["solid", "hatch", "stipple"];

export function getCategoryTexture(categoryId?: string | null): CategoryTexture {
  const id = categoryId?.trim();
  if (!id) return "solid";
  const m = CATEGORY_INDEX_BY_ID[id];
  if (m) return m.tex;
  // Unmapped (user-created): hash across all three textures, paired with the tone
  // hash so the two together spread custom categories over all 12 combinations.
  return TEXTURES[_stablePaletteIndex(`tex:${id}`, TEXTURES.length)] ?? "solid";
}

/** Muted category palette — all four Papier tones, in ladder order. */
const CATEGORY_MUTED_INDICES = [0, 1, 2, 3] as const;

/** Investment kind → semantic key. */
const INVESTMENT_SEM: Record<string, keyof ColorBag> = {
  stock: "accent",
  etf: "income",
  fund: "warn",
  real_estate: "transfer",
  pension: "accent",
  other: "muted",
};

/** The full resolved chart-colour API for one theme. */
export interface ChartColors {
  C: ColorBag;
  CATEGORICAL: readonly string[];
  CATEGORICAL_NEUTRAL: string;
  /** --h1..--h5, quietest first. */
  HEAT: readonly string[];
  /** Budget-bar STATUS fills. `over` is the expense role by definition, not a copy of it. */
  BUDGET: { ok: string; near: string; over: string };
  CHART_PALETTE: readonly string[];
  CATEGORY_MUTED_PALETTE: readonly string[];
  AXIS_TICK_SOFT: string;
  getCategoryColor: (categoryId?: string | null, color?: string | null) => string;
  INVESTMENT_COLORS: Record<string, string>;
}

function buildChartColors(p: RawPalette): ChartColors {
  const C = colorBag(p);
  const cat = p.categorical;
  const neutral = p.categoricalNeutral;
  const mutedPalette = CATEGORY_MUTED_INDICES.map((i) => cat[i] ?? neutral);

  const getCategoryColor = (categoryId?: string | null, color?: string | null): string => {
    const normalizedId = categoryId?.trim();
    if (normalizedId) {
      const m = CATEGORY_INDEX_BY_ID[normalizedId];
      if (m) return m.kind === "sem" ? C[m.key] : (cat[m.i] ?? neutral);
      // Unmapped (user-created) category: hash across the four tones. Paired with
      // getCategoryTexture this gives 12 stable identities, so a heavily-categorised
      // user still gets variety. The flat neutral is reserved for the genuine
      // "Overig" aggregate, never for a real category (ADR-0017).
      return cat[_stablePaletteIndex(`tone:${normalizedId}`, cat.length)] ?? neutral;
    }
    if (color) {
      return mutedPalette[_stablePaletteIndex(color, mutedPalette.length)] ?? neutral;
    }
    return neutral;
  };

  const INVESTMENT_COLORS: Record<string, string> = Object.fromEntries(
    Object.entries(INVESTMENT_SEM).map(([k, key]) => [k, C[key]]),
  );

  return {
    C,
    CATEGORICAL: cat,
    CATEGORICAL_NEUTRAL: neutral,
    HEAT: p.heat,
    BUDGET: { ok: p.budOk, near: p.budNear, over: p.expense },
    // The four ladder slots, in order. Previously this led with C.accent, which
    // mixed the brand sage into series identity; sage is brand/selection now.
    CHART_PALETTE: [cat[0]!, cat[1]!, cat[2]!, cat[3]!],
    CATEGORY_MUTED_PALETTE: mutedPalette,
    AXIS_TICK_SOFT: p.axisTick,
    getCategoryColor,
    INVESTMENT_COLORS,
  };
}

const LIGHT_COLORS = buildChartColors(LIGHT);
const DARK_COLORS = buildChartColors(DARK);

/** Resolve the full chart-colour API for the active theme. Pure — no DOM/hooks,
 *  so it is safe on the server. Components subscribe to theme changes via the
 *  `useChartColors()` hook (which calls this). */
export function resolveChartColors(isDark: boolean): ChartColors {
  return isDark ? DARK_COLORS : LIGHT_COLORS;
}

// ── Light-theme exports (SSR / report-PDF / settings / non-themed callers) ──────────
// These stay the LIGHT palette so existing direct importers are byte-for-byte
// unchanged. Dashboard chart components that follow the theme use useChartColors().

export const C = LIGHT_COLORS.C;
export const CATEGORY_MUTED_PALETTE: readonly string[] = LIGHT_COLORS.CATEGORY_MUTED_PALETTE;

/** The flat neutral (LIGHT). Reserved for a genuine "Other" aggregate — never for a
 *  real category, which always resolves to a tone (ADR-0017). */
export const CATEGORY_NEUTRAL: string = LIGHT_COLORS.CATEGORICAL_NEUTRAL;

/**
 * Axis-tick colour (LIGHT) — the role for chart axis labels and their hairlines.
 *
 * Chart axes used to read `C.subtle`, which is a different ROLE: `--c-text-subtle` is
 * specified as decorative text that is never load-bearing, while an axis label is the only
 * thing telling a reader what a bar is worth. Borrowing the decorative token made the axis
 * inherit a value chosen for something else, and made the axis silently follow any future
 * change to "subtle". `axisTick` exists precisely for this and is the value to use.
 *
 * The report/PDF surface renders light and imports the static palette, so it needs this
 * export; themed dashboard charts take `AXIS_TICK_SOFT` from `useChartColors()`.
 */
export const AXIS_TICK: string = LIGHT_COLORS.AXIS_TICK_SOFT;

/** Return a consistent muted category color (LIGHT). Chart components that must
 *  follow the theme should use `useChartColors().getCategoryColor` instead. */
export function getCategoryColor(categoryId?: string | null, color?: string | null): string {
  return LIGHT_COLORS.getCategoryColor(categoryId, color);
}

/**
 * A cell's fill on the delivered five-step heat ramp (`HEAT` / `--h1..--h5`).
 *
 * MISSING data (a day outside the range, `total < 0`) gets no fill at all — not a faint one.
 * A tenth-alpha wash still reads as "a little", so it competes with the quietest real level;
 * her spec is explicit that an empty cell shows nothing and lets the card show through. A day
 * with NO SPEND is not missing — it is real data and keeps h1.
 *
 * It lives here rather than beside its first caller because a second surface needs it: the
 * phone's category ribbon generated its own ramp with `color-mix` over the accent, so it drifted
 * away from the delivered steps the moment the accent moved — and two bucketings of one ramp is
 * two answers to the same question.
 */
export function heatFor(value: number, max: number, heat: readonly string[]): string {
  if (value < 0) return "transparent";
  if (value === 0) return heat[0] ?? "transparent";
  const ratio = max > 0 ? value / max : 0;
  const idx = Math.min(heat.length - 1, Math.max(0, Math.ceil(ratio * heat.length) - 1));
  return heat[idx] ?? heat[0] ?? "transparent";
}
