"use client";

import { MoreVertical } from "lucide-react";
import { cn } from "@/lib/utils";

interface CardMenuButtonProps {
  /** What the menu belongs to — it goes INTO the accessible name, not beside it. */
  cardTitle: string;
  label: string;
  onClick: () => void;
  active?: boolean;
  className?: string;
}

/**
 * The one affordance a card head may carry — v3.8 `regels.md` R6: **anything clickable is a
 * button.**
 *
 * Her mocks drew it as a text "⋯" and we built an icon button; asked which was intended, she
 * ruled for the button without reservation, and the reasons are all things a glyph cannot do: a
 * text character has no hit area, no accessible name, no focus ring, and it shifts shape and
 * optical height between fonts and platforms. What was a stylistic difference in the diff turned
 * out to be four accessibility defects wearing one costume.
 *
 * Her measures, and each earns its place:
 *
 * - **24x24 on a pointer, 44x44 on touch**, taken with negative margin so the head does not grow
 *   on a phone. A 24px target is fine for a mouse and below every touch guideline there is.
 * - **VERTICAL dots.** A card head is narrow; three dots stacked take a third of the width three
 *   dots in a row do.
 * - **The name carries the subject**: "More options for Trends", not "More options". Out of
 *   context a screen reader gives you fifteen identical buttons.
 * - **It takes its space in every state**, so revealing it on hover never moves the title.
 * - **Focus is a 2px ring at 1px offset**, and focus counts as hover: tabbing to a card and
 *   pointing at it are the same state.
 */
export function CardMenuButton({
  cardTitle,
  label,
  onClick,
  active,
  className,
}: CardMenuButtonProps) {
  const name = `${label} — ${cardTitle}`;
  return (
    <button
      type="button"
      data-card-menu
      onClick={onClick}
      aria-label={name}
      title={label}
      className={cn(
        "grid flex-shrink-0 place-items-center rounded-full transition-colors",
        // The negative margin is what keeps the bigger touch target from widening the head.
        "h-[44px] w-[44px] -m-[10px] [@media(hover:hover)]:h-6 [@media(hover:hover)]:w-6 [@media(hover:hover)]:m-0",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))] focus-visible:ring-offset-1",
        active ? "bg-bg-elevated text-text-primary" : "text-text-muted hover:bg-bg-elevated",
        className,
      )}
    >
      <MoreVertical size={13} strokeWidth={1.35} aria-hidden />
    </button>
  );
}
