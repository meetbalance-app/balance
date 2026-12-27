"use client";

import { RowCover } from "@/components/ui/row-icons";
import { useAmountsCovered } from "@/lib/amount-mask-context";
import { setAmountsCovered } from "@/lib/amount-mask";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";

/**
 * THE EYE — #1090 (F4), her placement of 20 September 2026, kept on 21 September after the
 * owner's sync ruling: "the eye 'Cover amounts' beside the theme stays in the chrome row". It is
 * a switch, not a progress, and a glyph that stands on every screen keeps the 11 September rule
 * ("the chrome row is the same on every screen") true; a privacy state you have to find in a menu
 * misses its point while someone is looking.
 *
 * The chip form of the theme switcher beside it: 24px square, 16px glyph, the row's muted ink.
 * The glyph is the STATE, like the sun and the moon — and since her build letter of 21 September
 * 2026 it draws the act, not an eye: a plate that slides over the plane the amount stands on,
 * parked left while the figures show and slid across while they are covered (`RowCover`, one of
 * the row's own shapes; the struck eye broke the row's icon rules — a sign inside a sign, five
 * shapes). The accessible name says the action.
 */
export function CoverAmountsSwitch({ className }: { className?: string }) {
  const t = useT();
  const covered = useAmountsCovered();
  return (
    <button
      type="button"
      onClick={() => setAmountsCovered(!covered)}
      aria-pressed={covered}
      aria-label={covered ? t("header.showAmounts") : t("header.coverAmounts")}
      title={covered ? t("header.showAmounts") : t("header.coverAmounts")}
      data-cover-amounts={covered ? "on" : "off"}
      className={cn(
        "flex h-[24px] w-[24px] items-center justify-center text-text-muted hover:text-text-primary",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
        className,
      )}
    >
      <RowCover size={16} strokeWidth={1.3} covered={covered} aria-hidden />
    </button>
  );
}
