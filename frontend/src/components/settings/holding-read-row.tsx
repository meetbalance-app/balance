"use client";

import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * ONE LINE PER THING YOU OWN — her panel 35, and the shape is the same on all three topics.
 *
 * Her own words for step 6: *"Bezittingen en Crypto volgen. Dezelfde familie, dezelfde vorm … Daar
 * heet het bedrag 'netto' en zijn de soorten anders, maar de regel is identiek."* So the regel is
 * one component and the three differences — what the amount means, what the second line says, and
 * when a holding counts as old — are arguments.
 *
 * WHAT IT IS NOT: it does not format money, it does not decide staleness, and it does not know what
 * a "kind" is. Every one of those is per-topic and each topic already has its own answer, measured
 * against its own rules — Assets prints a figure that can be negative, and the ageing threshold is
 * six months on Investments and per kind on Assets (her panel 22). A shared row that decided any of
 * them would be one rule pretending to be three.
 *
 * THE BAR IS ONE COLOUR ON PURPOSE. Her correction of 18 September withdrew colour-per-kind: the
 * bar measures SIZE, the kind stands beside it as a word, and there is no colour series with five
 * members to draw from. `--c1` is that one colour, in both themes; a debt's alone is clay, the
 * tone the allocation bar gives what is owed (her A12 of 5 October 2026).
 */
export function HoldingReadRow({
  name,
  kindLabel,
  identifier,
  amount,
  share,
  owed = false,
  pill,
  onOpen,
}: {
  name: string;
  /** The kind as a word, drawn as a micro-label. Never a colour — see the note above. Absent in
   *  a grouped list (her 35b): the group head says it, and the row keeps only the identifier. */
  kindLabel?: string;
  /** What identifies this one: an ISIN, a wallet address, an account. Omitted when there is none. */
  identifier?: string | null;
  /** Already formatted by the topic that owns it, so its notation and currency stay its own. */
  amount: ReactNode;
  /** Its part of the topic's own total, 0–1, or null when a rate is missing and it cannot be known. */
  share: number | null;
  /** A debt, whose share is filled in clay — see the note above. */
  owed?: boolean;
  /** The ageing marker, when this topic's own threshold says it is behind. */
  pill?: ReactNode;
  onOpen: () => void;
}) {
  const percent = share == null ? null : Math.round(share * 100);
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-expanded={false}
      className="flex w-full items-center gap-[18px] border-b border-border-soft pb-[11px] pt-[13px] text-left last:border-0"
    >
      <span className="flex min-w-0 flex-1 flex-col gap-[3px]">
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate text-sm font-medium text-text-primary">{name}</span>
          {pill}
        </span>
        {kindLabel || identifier ? (
          <span className="flex min-w-0 items-center gap-2">
            {kindLabel ? <span className="label-micro shrink-0">{kindLabel}</span> : null}
            {identifier ? (
              <>
                {/* The separator only exists when both sides do — a hairline with nothing after
                  it, or before it, is a mark for a thing that is not there. */}
                {kindLabel ? (
                  <span aria-hidden="true" className="h-[9px] w-px shrink-0 bg-border" />
                ) : null}
                <span className="truncate font-mono text-[11.5px] text-text-subtle">
                  {identifier}
                </span>
              </>
            ) : null}
          </span>
        ) : null}
      </span>
      <span className="flex w-[132px] flex-none flex-col items-end gap-[5px]">
        {/* TYPOGRAPHY HERE, MONEY AT THE CALL SITE. This span carries the size and the face and
          nothing else: `amount` is a ReactNode and this component does not know that it is money.
          The `num` utility — which is what guarantees uniform digit widths — belongs to whoever
          formats the figure, and `check-amount-tabular.mjs` reads it there. That gate says so
          itself about a value crossing a file boundary: it reports rather than resolves, "since
          the safe failure is a false alarm a human dismisses by protecting the renderer". Two
          carriers for one guarantee is how a rule comes apart later, so there is one. */}
        <span className="font-serif text-[19px] leading-none text-text-primary">{amount}</span>
        {percent != null ? (
          <span className="flex items-center gap-2">
            {/* 44x3 on the soft line, radius 2. The floor of 2% is so that a holding that exists
              still draws something: a bar of nought pixels says "no share", which is a different
              statement from "a small one". */}
            <span
              aria-hidden="true"
              className="h-[3px] w-[44px] overflow-hidden rounded-[2px] bg-border-soft"
            >
              <span
                data-share-fill
                className={cn(
                  "block h-full rounded-[2px]",
                  owed ? "bg-expense" : "bg-[color:rgb(var(--c1))]",
                )}
                style={{ width: `${Math.min(100, Math.max(2, percent))}%` }}
              />
            </span>
            <span className="w-[26px] text-right text-[11.5px] tabular text-text-subtle">
              {percent}%
            </span>
          </span>
        ) : null}
      </span>
    </button>
  );
}
