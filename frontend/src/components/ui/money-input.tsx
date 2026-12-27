"use client";

import { forwardRef } from "react";

import { cn } from "@/lib/utils";

/**
 * A field somebody types an AMOUNT into (#574).
 *
 * `type="number"` hands the browser the decision about what a valid number is, and in every browser
 * that is a POINT. A reader typing `1250,50` saw their comma in the box and the handler received an
 * empty string — the comma was discarded before any of our code ran. Dutch and German both type
 * commas and both are launch markets, and this is a money path: a figure that does not arrive is a
 * wrong balance, not an inconvenience.
 *
 * SO IT IS `type="text"`, and the loss is the spinner arrows. On an amount field those are worth
 * nothing — nobody steps to €280,000 in one-cent clicks — and `inputMode="decimal"` gives a phone
 * the numeric keypad, which is the thing those arrows were standing in for.
 *
 * IT HOLDS THE RAW STRING, deliberately. Parsing on every keystroke destroys a half-typed `12,` the
 * moment it is typed, and re-formatting under the cursor moves the caret. The caller reads the
 * number with `parseMoney` when it needs one, which is at submit, not at every character.
 */
export const MoneyInput = forwardRef<
  HTMLInputElement,
  {
    /** Exactly what the reader typed, kept as typed. */
    value: string;
    onValueChange: (raw: string) => void;
    className?: string;
    placeholder?: string;
    disabled?: boolean;
    onBlur?: React.FocusEventHandler<HTMLInputElement>;
    "aria-label"?: string;
    /** Set while the typed amount cannot be read — see `field-refusal.tsx`. */
    "aria-invalid"?: boolean;
    "aria-describedby"?: string;
    id?: string;
    required?: boolean;
    autoFocus?: boolean;
  }
>(function MoneyInput({ value, onValueChange, className, ...rest }, ref) {
  return (
    <input
      {...rest}
      ref={ref}
      type="text"
      inputMode="decimal"
      /* The keypad on a phone, and on a desktop it changes nothing. `numeric` would refuse the
         separator on iOS, which is the bug this component exists to remove. */
      autoComplete="off"
      value={value}
      onChange={(event) => onValueChange(event.target.value)}
      className={cn("tabular-nums", className)}
    />
  );
});
