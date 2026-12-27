"use client";

import { useId, useState } from "react";

import { cn } from "@/lib/utils";

/**
 * A form field and its error state — her `code/Veld.jsx`, in our idiom.
 *
 * TWO DECISIONS CARRY EVERYTHING HERE, both hers.
 *
 * 1. THE ERROR LINE TAKES THE HINT'S PLACE. Not under it — ON it. The hint slot is 15px tall
 *    whether or not anything is in it. A panel with twelve fields would otherwise grow 60px the
 *    moment three of them are wrong, and everything the reader was looking at moves. That is
 *    R10, which says movement may never change where text is: a form that jumps as you leave a
 *    field is the same defect as a card that resizes under the cursor, and it happens at the
 *    worst possible moment — the one where the reader is already being told they are wrong.
 *
 * 2. SLOW TO ARRIVE, EAGER TO LEAVE. Validation runs on BLUR, never on every keystroke: a field
 *    that turns red while you are still typing calls you wrong before you have finished. But once
 *    an error STANDS, every keystroke re-checks, so it can go the instant it is fixed.
 *
 * THREE CARRIERS, NO MOVEMENT — R11 generalised, colour never carries alone:
 *  - the label takes `--c-danger-text`
 *  - the hint slot carries the sentence, in the same ink
 *  - an INSET ring of 1px on the input. Inset, because a border going 1px -> 2px moves the
 *    content half a pixel, and that is the movement rule 1 exists to prevent, one element down.
 *  - plus `aria-invalid` and `aria-describedby`, which cost no pixels at all.
 *
 * CLAY, NOT BRONZE. A card that could not refresh gets bronze: nothing there was filled in
 * wrongly, the bank did not answer. A FIELD is the user and a CARD is the world — so this is
 * `--c-danger`.
 *
 * WHAT THIS COMPONENT DOES NOT DO, because it is the panel's job and is documented with her
 * `Veld`: Save is never disabled. A grey button that does not say why is more hostile than one
 * that tells you what is wrong and puts the cursor there — the same reasoning as R14. The
 * summary of what failed goes UNDER the buttons, not above, because it appears only after an
 * attempt and above it would push the button out from under the cursor.
 */
export interface FieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** The resting sentence. Gives way to the error, never sits beside it. */
  hint?: string;
  /** Returns the sentence to show, or null when the value is fine. */
  validate?: (value: string) => string | null;
  type?: "text" | "email" | "password" | "number" | "tel";
  placeholder?: string;
  disabled?: boolean;
  /** Why it is disabled — the hint slot carries this instead, so the row still says something. */
  disabledReason?: string;
  inputMode?: "text" | "numeric" | "decimal" | "email" | "tel";
  autoComplete?: string;
  className?: string;
}

export function Field({
  label,
  value,
  onChange,
  hint,
  validate,
  type = "text",
  placeholder,
  disabled,
  disabledReason,
  inputMode,
  autoComplete,
  className,
}: FieldProps) {
  const [error, setError] = useState<string | null>(null);
  const id = useId();
  const hintId = `${id}-hint`;

  const handleChange = (next: string) => {
    // Re-check ONLY while an error stands — eager to leave, slow to arrive.
    if (error && validate) setError(validate(next));
    onChange(next);
  };

  const tone = error ? "text-danger" : "text-text-muted";

  return (
    <label className={cn("flex min-w-0 flex-col gap-[5px]", className)}>
      <span
        className={cn(
          "label-micro",
          /* The `!` is now REDUNDANT, and the reason is worth keeping rather than the rule.
             `.label-micro` used to sit among the utilities, where `label-micro text-danger` was
             decided by generation order and the class won — the label never turned, the first of
             the three carriers R11 asks for silently absent. It has since moved to @layer
             components (globals.css:814), so a colour utility is a modifier that wins on its own.
             Left in place because removing three `!important`s is a rendering change, not a
             comment fix; see #261. */
          disabled ? "!text-text-subtle" : error ? "!text-danger" : "text-text-muted",
        )}
      >
        {label}
      </span>

      <input
        id={id}
        type={type}
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        inputMode={inputMode}
        autoComplete={autoComplete}
        onChange={(e) => handleChange(e.target.value)}
        onBlur={(e) => validate && setError(validate(e.target.value))}
        aria-invalid={error ? true : undefined}
        aria-describedby={hintId}
        className={cn(
          "rounded-input border border-[color:var(--ctl-line)] bg-ctl-bg px-[11px] py-[8px] text-[13px] text-text-primary",
          /* Her hover: an inset ring and NO change of ground — "een veld is geen knop". A ground
             that lights up says "press me", which is the wrong promise on something you type in. */
          "hover:shadow-[inset_0_0_0_1px_rgb(var(--c-border-strong))]",
          "focus:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
          disabled && "opacity-45",
          // INSET, not a thicker border: a border going 1 -> 2 moves the text half a pixel.
          error && "shadow-[inset_0_0_0_1px_rgb(var(--c-danger))]",
        )}
      />

      {/* THE FIXED SLOT — 15px, empty or not. Nothing here ever moves. */}
      <span
        id={hintId}
        role={error ? "alert" : undefined}
        className={cn(
          "min-h-[15px] text-[10.5px] leading-[1.4]",
          disabled ? "text-text-subtle" : tone,
        )}
      >
        {disabled ? disabledReason : (error ?? hint)}
      </span>
    </label>
  );
}
