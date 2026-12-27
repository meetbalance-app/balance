"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";

import { writePreference } from "@/lib/reader-prefs";
import { useEffect, useState } from "react";
import { RowContrast } from "@/components/ui/row-icons";
import { stroke16 } from "@/lib/icon-stroke";
import { cn } from "@/lib/utils";

type ThemeOption = "light" | "dark" | "system";

interface ThemeSwitcherProps {
  className?: string;
  /**
   * `chip` is her chrome-row control and carries her measure: 24px square, the same box as the
   * cards button beside it — a 16px glyph with 4px of air all round. `row` is the same control standing in a settings row on the phone,
   * where 22px would be a smaller tap target than the one it replaced. `segment` is one cell of
   * the header's tools pill, which owns the border, the ground and the height, so a segment
   * brings none of its own.
   */
  variant?: "chip" | "row" | "segment";
  ariaLabel?: string;
  labels?: {
    light: string;
    dark: string;
    system: string;
  };
}

const OPTIONS: readonly ThemeOption[] = ["light", "dark", "system"];

function normalizeTheme(value: string | undefined): ThemeOption {
  return OPTIONS.includes(value as ThemeOption) ? (value as ThemeOption) : "system";
}

// English fallbacks; callers pass localized labels via the `labels` prop.
const DEFAULT_LABELS = {
  light: "Light",
  dark: "Dark",
  system: "System",
} as const;

export function ThemeSwitcher({
  className,
  variant = "chip",
  ariaLabel,
  labels = DEFAULT_LABELS,
}: ThemeSwitcherProps) {
  const { theme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  /**
   * A STORED VALUE WE DID NOT WRITE PINS THE PALETTE, and it used to do so behind a control that
   * claimed the opposite. next-themes reads `balance-theme` and writes it onto `<html>` as a class
   * without checking it against anything (`localStorage.getItem(key) || defaultTheme`), so a value
   * outside these three — a leftover vocabulary, a hand-edit, an extension — lands as `class="auto"`.
   * Nothing then matches `.dark`, the page paints LIGHT on a machine set to dark, `color-scheme`
   * goes light with it, and this button reads the same value through `normalizeTheme` and shows
   * Auto. Measured on the running app: stored `auto`, machine dark, page `rgb(241,239,233)`.
   *
   * The button was already the only place that knew the three states, so it is the place that
   * heals: one write of "system" and the reader is back on the setting the control is showing them.
   * The bound is stated rather than hidden — next-themes' own no-flash script runs while the
   * document parses, before any React effect, so a corrupted value still paints ONE frame of the
   * wrong palette. It cannot survive that frame, and it cannot come back.
   */
  useEffect(() => {
    if (theme !== undefined && normalizeTheme(theme) !== theme) {
      setTheme("system");
    }
  }, [theme, setTheme]);

  const activeTheme: ThemeOption = !mounted ? "system" : normalizeTheme(theme);

  const labelMap: Record<ThemeOption, string> = {
    light: labels.light,
    dark: labels.dark,
    system: labels.system,
  };

  const currentLabel = labelMap[activeTheme];
  const controlLabel = ariaLabel ?? `Theme: ${currentLabel}`;

  /**
   * ONE CONTROL THAT CYCLES — owner's ruling of 4 August 2026, and it overrides her C4.
   *
   * Her C4 answer kept three segments: sun · moon · "Auto". The reason recorded there was that
   * system is the DEFAULT state and has no self-evident picture, so it gets a word rather than a
   * riddle. That argument still stands for a settings screen; it stopped standing for the header,
   * where three controls made the busiest object on the bar out of a preference nobody changes
   * twice a year.
   *
   * The trade is stated rather than hidden: with one control the reader can no longer see all
   * three states at once. What replaces it is the label — the button always says which state it
   * is IN, and pressing it moves to the next. Light -> dark -> auto -> light.
   *
   * The order is `OPTIONS` above — the same list the stored value is validated against, so the
   * states this control can reach and the states it will accept cannot drift apart.
   */
  const next = OPTIONS[(OPTIONS.indexOf(activeTheme) + 1) % OPTIONS.length]!;

  return (
    <button
      type="button"
      onClick={() => {
        setTheme(next);
        /* next-themes owns `balance-theme` and writes it itself, so this does not write the
           mirror — it hands the SAME choice to the server, where the reader's other devices can
           find it. Two writers on one key would be a second definition; this is one writer and
           one courier. */
        void writePreference("theme", next);
      }}
      title={currentLabel}
      aria-label={`${controlLabel}: ${currentLabel}`}
      className={cn(
        /* R10b — NO transition on a property that resolves from a theme var. `transition-colors` covers color and background-color, and both take their value from a var: on a theme switch the transition holds the OLD resolved colour for its duration, so the control keeps the light ink while the ground has already flipped. She counts 0 of these in the header, and the two times it went wrong in this project were both invisible on a screenshot. */
        "flex items-center justify-center gap-[6px] text-text-muted hover:text-text-primary",
        /* Her chrome row measures five controls and names four of them: cards 22, theme 22,
           NL 11.5px, Zen a 32px circle, avatar 32. This one drew 29x28 — wider than the cards
           button on its left and a different height from both its neighbours, which is the
           unevenness you see before you can say what it is. */
        variant === "chip"
          ? "h-[24px] w-[24px]"
          : variant === "row"
            ? "h-[28px] px-[8px]"
            : "h-full px-[10px]",
        className,
      )}
    >
      {/* The glyph is the STATE, not the action: sun while light, moon while dark, a screen while
        following the device.

        The word "Auto" stood here, on the argument that system has no self-evident picture. Owner's
        ruling of 6 August 2026 replaces it with a glyph for a reason the argument had no answer to:
        a word is 46px wide and an icon is 33, so the control CHANGED SIZE as you cycled it, and
        everything to its left in the header pill moved with it. A control that resizes when you
        press it is worse than a picture that needs learning once. The accessible name still says
        the state in words.

        THE THIRD STATE IS NO LONGER A SCREEN. A monitor draws the object the setting is read
        from; a circle split light/dark draws what you get. That is the row's rule, and the
        requirement that made "Auto" a glyph in the first place still holds — all three are 16px,
        so the button does not move when you press it.

        TWO STROKE WIDTHS, ONE LINE. The sun and the moon come from lucide (24-unit grid) and so
        need `stroke16(1.3)`; the half-circle is drawn on 16 and takes 1.3 straight. Both paint
        1.30px at 16px. Given lucide the raw 1.3 — which is what stood here — it paints 0.87px,
        and that is why this glyph read paler than the book beside it. */}
      {activeTheme === "light" ? (
        <Sun size={16} strokeWidth={stroke16(1.3)} />
      ) : activeTheme === "dark" ? (
        <Moon size={16} strokeWidth={stroke16(1.3)} />
      ) : (
        <RowContrast size={16} strokeWidth={1.3} />
      )}
    </button>
  );
}
