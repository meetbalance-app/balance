"use client";

import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * THE REFUSAL OF AN AMOUNT FIELD — her answer B1 of 24 September 2026: *"Overal de weigerzin,
 * ook op deze drie plekken. Een bedrag dat stil wordt genegeerd, leest als opgeslagen, en dat is
 * erger dan een fout."*
 *
 * A field whose amount cannot be read keeps what was typed, carries `aria-invalid`, points at this
 * sentence with `aria-describedby`, and wears the inset ring `Field` uses — inset, because a border
 * going 1 -> 2 moves the text half a pixel. Nothing is sent, and the sentence goes on the next
 * keystroke. One sentence for every such field (`common.amountUnreadable`), so a reader learns it
 * once.
 *
 * `--c-danger`, not bronze: a field is the user and a card is the world (see `field.tsx`).
 */
export const REFUSED_RING = "shadow-[inset_0_0_0_1px_rgb(var(--c-danger))]";

/**
 * WHERE IT STANDS — her answer of 25 September 2026, one rule for every field: on the place
 * of the field's hint, which gives way to it (R10, as `Field` does), so nothing moves; a field
 * without a hint has it under the field. The first case passes `className`, the hint's own
 * place and type, which stands in for the margin and size under a field. Danger ink either way.
 */
export function FieldRefusal({
  id,
  className = "mt-[5px] text-[11.5px] leading-[1.35]",
  children,
}: {
  id: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <p id={id} role="alert" className={cn(className, "text-danger")}>
      {children}
    </p>
  );
}
