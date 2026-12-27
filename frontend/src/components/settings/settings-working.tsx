"use client";

import { Children, type ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * THE UITWERKING — the third of the designer's four shapes, and the one that separates a finding
 * from a notification.
 *
 * It stands on eleven of the twenty topics: the ones where there is something to work out. What
 * goes in it is what the settings above it MEAN — the month a salary day actually produces, the
 * answer to "do this app ID and this key belong together" — and the point of the shape is that it
 * STAYS. A toast says something happened and then leaves; this says something is the case, and a
 * reader who scrolls back must still find it.
 *
 * Two arrangements, both hers:
 *   - an ANSWER (30px serif) with a reading line under it, for a verdict that fits in a few words
 *   - plain prose, for a refusal that needs its whole sentence — panel 23b stacks the headline,
 *     the provider's own words and the help for that error code, and all three have to be legible
 *
 * The tone colours the answer only. `income`/`expense`/`warn` are the semantic text tokens, which
 * ADR-0017 splits from the fills — `text-income` resolves to `--c-income-text`, not `--c-income`.
 */
export function SettingsWorking({
  answer,
  control,
  aside,
  tone = "neutral",
  className,
  role,
  children,
}: {
  /** The verdict in a few words. Omit it when the finding needs its whole sentence. */
  answer?: ReactNode;
  /**
   * The control that PRODUCES the finding, when the two belong in one block — Enable Banking's
   * key test is drawn that way: the question and its button at the top, a gap, and the answer
   * underneath. Keeping them in one card is the point; a verdict floating away from the button
   * that asked for it is the toast problem again, one step removed.
   */
  control?: ReactNode;
  /**
   * A graphic that belongs BESIDE the answer rather than under it — her Sync panel puts the
   * day track to the right of "4x a day", bottom-aligned with the reading line, so the figure
   * and the shape of the day are read together instead of one after the other.
   *
   * THE ANSWER COLUMN IS FIXED AND THE GRAPHIC TAKES THE REST — the opposite way round from her
   * markup, and the reason is that her example sentence is longer than ours. She gives the graphic
   * `flex: 1 1 0` with `min-width: 300px`, so it grows into whatever the sentence leaves over;
   * with her copy that lands on 309px and with ours on 797, and the owner called 797 too wide to
   * look tidy. Pinning it at her 309 instead came out too narrow.
   *
   * So the rule is taken from her other two numbers rather than from the one they happened to
   * produce: the answer column gets the 520px it is capped at anyway, the gap is her 34, and the
   * graphic takes the remainder — 370px in a 964 column. That is the geometry her drawing HAS
   * whenever the sentence reaches its cap, and it stops moving when the sentence is short.
   */
  aside?: ReactNode;
  tone?: "neutral" | "income" | "expense" | "warn";
  className?: string;
  /**
   * `"alert"` on a refusal, and it belongs on the WHOLE block rather than the headline: the
   * provider's own words and the help for the error code are the other two thirds of the answer,
   * and a screen reader that announces only the first sentence gets the ratling without the why.
   */
  role?: string;
  /** The reading line under the answer, or the body when there is no answer. */
  children?: ReactNode;
}) {
  /* `children` arrives as an ARRAY OF NULLS when a caller writes two conditional branches and
     neither resolves — truthy, so a naive check opened the gap and an empty body under a
     control with no verdict yet. Flattening and filtering is what makes "is there anything to
     show" answerable. */
  const body = Children.toArray(children).filter(Boolean);
  // `aside` is a ReactNode, so `aside && "…"` can evaluate to 0 — which `cn` refuses.
  const hasAside = Boolean(aside);
  const hasBody = body.length > 0;

  return (
    <div role={role} className={cn("rounded-card border border-border bg-bg-tint p-5", className)}>
      {control}
      {/* NO RULE BETWEEN THE LABEL AND THE ANSWER — her house rule A of 17 September 2026, and it
        undoes what stood here. A hairline under "what this means" makes that label a COLUMN HEAD,
        which is the exact mistake her panel 28 had just cleaned out of the card's opening line.
        The kicker and the answer are one thing; a 12px gap is what separates them.

        One place, twelve blocks: every uitwerking in settings that hands up a control came through
        this line. */}
      {control && (answer || hasBody) ? <div className="h-3" /> : null}
      <div className={cn(hasAside && "flex flex-col gap-6 sm:flex-row sm:items-end sm:gap-[34px]")}>
        <div className={cn(hasAside && "min-w-0 sm:w-[520px] sm:flex-none")}>
          {answer ? (
            <p
              className={cn(
                "font-serif text-[30px] leading-[1.1] tracking-[-0.01em]",
                tone === "income" && "text-income",
                tone === "expense" && "text-expense",
                tone === "warn" && "text-warn",
                tone === "neutral" && "text-text-primary",
              )}
            >
              {answer}
            </p>
          ) : null}
          {hasBody ? (
            <div
              className={cn(
                /* MUTED, NOT SECONDARY — hers, in all twelve uitwerking blocks she draws:
                rgb(110,99,85) is `--c-text-muted`, and secondary is one step darker. It is also
                what the canonical reading line in `card-header.tsx` uses. */
                "text-[11.5px] leading-[1.45] text-text-muted [text-wrap:pretty]",
                answer ? "mt-1" : "",
              )}
            >
              {body}
            </div>
          ) : null}
        </div>
        {hasAside ? <div className="min-w-0 sm:flex-1">{aside}</div> : null}
      </div>
    </div>
  );
}
