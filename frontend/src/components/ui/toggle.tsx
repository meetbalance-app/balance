"use client";

import { cn } from "@/lib/utils";

interface ToggleProps {
  checked: boolean;
  onChange: (next: boolean) => void;
  /** Accessible name. A switch with no visible label needs one. */
  label: string;
  disabled?: boolean;
  /** `md` is the settings-list size; everything else is `sm`. */
  size?: "sm" | "md";
  /**
   * `warn` is for switches whose ON state means "excluded / not counted" rather than
   * "enabled" — the colour is carrying that meaning, so it stays. Measured against the same
   * knobs: 3.75:1 light, 6.86:1 dark.
   */
  tone?: "accent" | "warn";
  title?: string;
  className?: string;
}

const SIZES = {
  /* HER M6d (the builder, §4): a switch inside a flyout row is 30×17 with a 13px knob — the
     dashboard's 36×20 read as the row's biggest thing beside 13px text. Same 2px inset, same
     ring; only the box is hers. Offered on the track alone: a loose `Toggle` keeps its two. */
  xs: { track: "h-[17px] w-[30px]", knob: "h-[13px] w-[13px]", travel: "translate-x-[13px]" },
  sm: { track: "h-5 w-9", knob: "h-4 w-4", travel: "translate-x-4" },
  md: { track: "h-6 w-11", knob: "h-5 w-5", travel: "translate-x-5" },
} as const;

/**
 * The app's switch — one component, so the one thing a switch has to do keeps working.
 *
 * That thing is stating WHICH WAY IT IS SET, and nine hand-rolled copies were failing it: a
 * `bg-white` knob on `bg-border-strong` measures 1.62:1 in light, and on `bg-bg-elevated` 1.18:1.
 * The knob dissolved into its own track, so "off" read as an empty pill rather than a position.
 *
 * The first fix moved the FILLS to clear 3:1 (handoff v3.4 §7). Built, it did not work, and the
 * v3.5 delivery rejects it with the reason: the darker off-track landed almost as dark as the ON
 * track, so both states read as equally heavy blocks and only the knob's POSITION carried the
 * state; and in dark the knob flipped from light to dark between positions, which reads as a
 * fault rather than as a switch. The fill was being asked to carry the knob's contrast AND tell
 * the state, and those two want opposite values.
 *
 * So the contrast moved to a 1px RING around the knob, which frees the fill to do only the
 * second job: solid = on, empty with a line = off. Grounds named, per the handoff's meetregel —
 * a contrast figure without its ground is not a figure:
 *
 *   light  ring  #78715F   4.66:1 vs knob #FCFAF6 · 4.00:1 vs off-track #EDE9DF
 *   light  on    #556B57   5.55:1 vs knob, on fill alone — the ring does nothing there
 *   dark   ring  #1F2731  10.58:1 vs knob #DCD8CC · 5.04:1 vs on-track #8298AA
 *
 * Track 36x20, knob 16px, 2px inset — her sizes; an earlier 44x24 read too big beside the
 * dashboard's 26-29px controls. No transition, deliberately: the two states are separate
 * branches with fixed colours so the control paints immediately (v3.5 open-punten §3).
 *
 * WCAG exempts disabled controls, which is why the disabled state may drop to 40% opacity.
 */
/**
 * The switch's APPEARANCE, with no interaction of its own.
 *
 * Split out because a switch is not always the thing you click. In the delivered cards modal the
 * whole 42px row carries `role="switch"` and the pill is drawn inside it — a label beside a 36px
 * target is a much better thing to hit than the 36px target alone. A row that owned its own
 * interaction would otherwise have to re-draw the pill, and the ring argument that makes this
 * control readable would then exist in two places and drift.
 */
export function ToggleTrack({
  checked,
  size = "sm",
  tone = "accent",
  className,
}: {
  checked: boolean;
  size?: "xs" | "sm" | "md";
  tone?: "accent" | "warn";
  className?: string;
}) {
  const s = SIZES[size];
  return (
    <span
      className={cn(
        "relative inline-flex flex-shrink-0 items-center rounded-full border-2",
        s.track,
        checked
          ? tone === "warn"
            ? "border-transparent bg-warn"
            : "border-transparent bg-toggle-track-on"
          : // OUTLINE, not ring: `focus-visible:ring-2` writes the same --tw-ring-* variables,
            // so a ring here would vanish exactly when the control is focused.
            "border-transparent bg-toggle-track-off outline outline-1 -outline-offset-1 outline-toggle-track-off-line",
        className,
      )}
    >
      <span
        className={cn(
          /**
           * THE RING STAYS, in all four combinations — her ruling of 2 August, and it is R3b.
           *
           * Measured, both themes, knob against track:
           *
           *     light   ON 15.83:1   OFF 1.16:1
           *     dark    ON  1.00:1   OFF 9.34:1
           *
           * Her cell said the ON knob carries no ring, which holds in light and inverts in dark,
           * where knob and on-track are the SAME COLOUR. Her answer was not to give dark a second
           * knob colour: the two tracks sit at opposite ends of the lightness scale by
           * construction, so a knob that stands out on one disappears on the other — that repair
           * fixes dark-on and breaks dark-off (9.34 to about 1.35). One knob colour, four
           * combinations, and only the ring answers all four.
           *
           * And it is R3b said plainly: a fill that does not clear 3:1 gets a hairline, and the
           * hairline IS the replacement. She had been applying that rule to data surfaces only,
           * not to controls.
           */
          "pointer-events-none inline-block transform rounded-full bg-toggle-knob",
          /* INSET, which is what her cell says twice: "inset 0 0 0 1px var(--toggle-knob-ring), in
             beide standen en beide thema's". Tailwind 3.4 leaves `--tw-ring-inset` empty unless
             `ring-inset` is on the element, so `ring-1` alone compiles to an OUTSET shadow — the
             knob then measures 18px inside a 20px track instead of her 16 with 2px of air, and in
             dark, where her own fixture measures knob against on-track at 1,00:1, the ring is the
             only thing left making the knob a knob. */
          "ring-1 ring-inset ring-toggle-knob-ring",
          s.knob,
          checked ? s.travel : "translate-x-0",
        )}
      />
    </span>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  disabled,
  size = "sm",
  tone = "accent",
  title,
  className,
}: ToggleProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      title={title}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "inline-flex cursor-pointer items-center rounded-full",
        "disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]",
        className,
      )}
    >
      <ToggleTrack checked={checked} size={size} tone={tone} />
    </button>
  );
}
