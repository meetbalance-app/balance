/**
 * THE LADDER, IN SECONDS — the framer-motion half of `SPEC/beweging.md` v5.0.
 *
 * The CSS half is `--t-*` in `globals.css` and Tailwind's re-pointed defaults, and between them
 * they cover every `transition` in the tree. They do not cover framer-motion: it writes its values
 * onto the element from JS, so a `transition={{ duration: 0.3 }}` is invisible to a stylesheet and
 * to `check-motion-ladder.mjs` alike. That is where the twelve durations actually lived — 38 of
 * them spelled as decimals across the dashboard, in six different values, none of them named.
 *
 * SO WHY A SECOND COPY OF THE NUMBERS. Because there is no third option: framer needs a JS number
 * and CSS needs a CSS token, and a `getComputedStyle` read at every mount is a layout thrash for a
 * constant. The copy is made safe the same way `src/lib/colors.ts` is — a gate mirrors it against
 * `globals.css` (`check-motion-ladder.mjs`), so the two cannot drift without the build saying so.
 * A copy that is checked is a cache; a copy that is not is a second opinion.
 *
 * NO SPRINGS. Her file rules them out in one line and gives the reason with it: a spring is
 * playful, and this is somebody's money. A `type: "spring"` overshoots and settles, which is an
 * object with momentum; every one of the five below decelerates to a stop and stays there.
 */

/** The rungs, in seconds, because that is the unit framer-motion takes. */
export const T = {
  /** 90ms — a press, a tick, a toggle. Answers a hand. */
  tik: 0.09,
  /** 140ms — the cursor's own rung: row hover, and the unqualified colour sites. */
  vinger: 0.14,
  /** 180ms — a chevron turning, a card answering the cursor. */
  kaart: 0.18,
  /** 300ms — content arriving or leaving: opacity, blur, a menu, a tooltip. */
  vlak: 0.3,
  /** 240ms — a drawer opening, a card being set down. Closing is 160, written out in the CSS. */
  lade: 0.24,
  /** 560ms — geometry that is not a drawer: Zen, card height. */
  vorm: 0.56,
  /** 760ms — the page's ground, the theme, and the orb's level. */
  kamer: 0.76,
} as const;

/**
 * Leaving, x 0,6 — her rule 2. On the way out the reader has already decided.
 *
 * A function rather than a second table, and NOT exported: the multiplier is the decision, and
 * three more exported constants would be three more numbers to keep in step with the first five.
 */
const weg = (d: number) => d * 0.6;

/** Geometry. Comes to rest; does not spring. `--ease`. */
export const EASE = [0.33, 1, 0.68, 1] as const;
/** Everything that leaves. `--ease-weg`. */
const EASE_WEG = [0.4, 0, 1, 1] as const;

/** Geometry arriving: `--t-vorm` on `--ease`. The shape most of this dashboard needs. */
export const vorm = { duration: T.vorm, ease: EASE } as const;
/** Geometry leaving. */
export const vormWeg = { duration: weg(T.vorm), ease: EASE_WEG } as const;
/** Content arriving or leaving — opacity, blur. Colour and opacity take plain `ease`. */
export const vlak = { duration: T.vlak, ease: "easeInOut" } as const;

/**
 * A PANEL, A SHEET, A DIALOG — one preset, because they were four different ones.
 *
 * All four travelled on a `type: "spring"` with its own damping and stiffness (28/260, 28/250,
 * 30/260, 32/320) — four springs nobody could compare, for the same gesture. This is geometry
 * arriving: `--t-vorm` on `--ease`. Leaving goes on the `exit` variant rather than here, because
 * framer reads one `transition` for both directions.
 */
export const panelIn = { duration: T.vorm, ease: EASE } as const;
export const panelUit = { duration: weg(T.vorm), ease: EASE_WEG } as const;

/**
 * A MENU. Her one sanctioned exception to "one kind of movement per face": `beweging.md` gives
 * the card menu "opacity + 4px omhoog" and names both. In at `--t-vlak`, out at 180ms — she writes
 * that number out rather than deriving it, and 300 x 0,6 = 180 exactly, so the two agree.
 *
 * DERIVED FROM `vlak`, NOT NAMED AS A RUNG. It used to read `T.vinger`, which was 180 and is now
 * her 140: the menu would have left 40ms sooner without anyone deciding that. The derivation is
 * the sentence above, so it survives a rung moving under it.
 */
export const menuIn = { duration: T.vlak, ease: "easeInOut" } as const;
export const menuUit = { duration: weg(T.vlak), ease: "easeInOut" } as const;
