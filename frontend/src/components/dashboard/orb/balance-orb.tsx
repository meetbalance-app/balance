"use client";

import { forwardRef } from "react";

import "./balance-orb.css";

/**
 * THE ORB IS A SUNDIAL — 'Stand', her chosen direction of 16 August 2026.
 *
 * The hole with gold standing in it is gone. There is a needle on a lit plate, and **the length
 * of its shadow is the answer**: full is a stub, empty reaches the rim. Nothing is filled and
 * nothing is measured off a scale — you read a shadow, which is a thing people have read without
 * being taught since before there were numbers.
 *
 * THE DIRECTION NEVER CHANGES, and that is the load-bearing decision rather than a style: 24°
 * below the horizon to the right, always. A shadow that swung round the plate would mean TIME,
 * and this object is about money — that is exactly the confusion this shape cannot afford.
 *
 * WHAT DID NOT CHANGE. The denominator (`SPEC/orb-maandruimte.md`, untouched):
 *
 *     level = safe_now / (safe_now + spent_this_month) x 100
 *
 * and the rule it serves: **the level is DATA and moves only when the amount moves.** Everything
 * that reports a STATE happens with the needle or the light, never with the length of the shadow.
 * `Denkt` sweeps the shadow 16° and leaves its length alone — only the sun moves, not the money.
 *
 * THE FOUR FORMULAS LIVE IN THE STYLESHEET, not here, and deliberately: they are all functions of
 * one number, so the CSS registers `--orb-n` with `@property` and derives length, blur, glow and
 * the light's position from it. That also makes the whole object animate on one interpolated
 * value at `--t-kamer` instead of four hand-synchronised transitions.
 */
export type OrbState = "rust" | "inzicht" | "denkt" | "gedimd";

/**
 * R25, and the sundial makes it sharper than the gold ever did: **only the meter has a shadow
 * that measures.**
 *
 * - `meter` — 52px. Its shadow is the reading. Exactly one on screen.
 * - `merk` — 22px. Beside the wordmark, with a FIXED short shadow. A brand mark is a picture of
 *   the meter, not a measurement.
 * - `besturing` — 34px. The send button: a needle and no shadow at all. A control has no reading
 *   to give, and a second shadow on screen would be a second meter.
 */
type OrbRole = "meter" | "merk" | "besturing";

export interface BalanceOrbProps {
  /**
   * Safe-to-spend as a percentage of the month's room (0-100). The only number the orb carries,
   * and only the meter reads it.
   */
  level: number;
  role?: OrbRole;
  state?: OrbState;
  /** Diameter in px. Defaults to the role's own size: 52 / 34 / 22. */
  size?: number;
  /** The whole accessible name, already translated. A shadow's length tells a screen reader
   * nothing — the amount has to be in the text. */
  label: string;
  expanded?: boolean;
  /** Stop the sweep and the pulse. More than one orb on a page and the animations pile up. */
  quiet?: boolean;
  onClick?: () => void;
  className?: string;
}

/* `orbLevel` MOVED to `../month-room`, and "in ONE place" is why. It said that already, and it
   was true of the orb alone — the safe-to-spend card beside it answered the same question from
   `safe_to_spend + monthly_burn` and never read what was actually spent. The definition now lives
   in a module both surfaces import, so a second copy cannot be written without noticing. */

/**
 * THE MARK'S FIXED STAND. 65 was the gold's; it stays the number, because what it means is
 * unchanged — a mark is read once, at a stand nobody is meant to measure.
 *
 * NO `MIN_LEVEL` ANY MORE, and its disappearance is the point. The bore clamped up to 6 because
 * below that there was no gold left to see, so an empty month drew a sliver that was not true.
 * A shadow has the opposite floor: at n=0 it reaches the rim and stops. Empty has a bottom, and
 * it is a real reading rather than a rounding.
 */
const BRAND_LEVEL = 65;

const ROLE_SIZE: Record<OrbRole, number> = { meter: 52, besturing: 34, merk: 22 };

export const BalanceOrb = forwardRef<HTMLButtonElement, BalanceOrbProps>(function BalanceOrb(
  { level, role = "meter", state = "rust", size, label, expanded, quiet, onClick, className },
  ref,
) {
  /* A mark ignores `level` outright rather than trusting every caller to pass the right one, and
     a control has no level at all — the failure this guards against is a second meter appearing
     by accident, which `toestanden.json` forbids in as many words. */
  const n =
    role === "merk"
      ? BRAND_LEVEL
      : Math.min(100, Math.max(0, Math.round(Number.isFinite(level) ? level : 0)));
  const dimmed = state === "gedimd";

  return (
    <button
      ref={ref}
      /* NEVER `submit`, even where this is the send button. R25's gate refuses orb material on a
         submit control, and her own ijkpunt draws the send button as `type="button"` with an
         onClick for the same reason. */
      type="button"
      className={["bal-orb", className].filter(Boolean).join(" ")}
      data-state={state}
      /* R25 reads this: exactly one "meter", one "merk", and no shadow on a "besturing". */
      data-orb={role}
      data-quiet={quiet ? "true" : undefined}
      style={
        {
          "--orb-n": n,
          "--orb-size": `${size ?? ROLE_SIZE[role]}px`,
        } as React.CSSProperties
      }
      aria-label={label}
      aria-expanded={expanded}
      aria-hidden={dimmed || undefined}
      tabIndex={dimmed ? -1 : undefined}
      onClick={onClick}
    >
      {/* The plate is the whole hit target, "ook waar niets staat" — so it fills the button and
        the children are decoration hanging off its centre. */}
      <span className="bal-orb__plate">
        <i className="bal-orb__shadow" />
        <i className="bal-orb__needle" />
        {/* Inzicht's ink dot, at a fixed corner of the plate — see the note on `.bal-orb__dot` in
          the stylesheet for why it is NOT pinned to the shadow's end. This comment said "at the end
          of the shadow" for as long as the trigonometry lived here, and the help copied it from
          here after the trigonometry was removed. It sits ON the plate rather than on the screen,
          which is why it is ink and not the accent colour. */}
        <i className="bal-orb__dot" />
      </span>
    </button>
  );
});
