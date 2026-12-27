"use client";

import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { SettingsIntroBand } from "./section-card";

/**
 * THE CARD'S ROW SHAPE, from her §5: "rijen gescheiden door een haarlijn".
 *
 * A setting is a sentence and a control, and she puts them side by side — what it is on the
 * left, what it is set to on the right. The components were built the other way round, label
 * stacked over a full-width input, which reads as a form rather than a list of decisions and
 * makes every row as tall as its longest hint.
 *
 * The rows divide themselves rather than the card spacing them: `SettingRows` puts the hairline
 * BETWEEN children, so a row can be added or hidden without leaving a rule against nothing.
 */
export function SettingRows({
  children,
  className,
  intro,
}: {
  children: ReactNode;
  className?: string;
  /**
   * Draw the topic's intro band at the top of this card — her panel 27. OPT-IN rather than
   * automatic, because only the section knows which of its cards is the first one, and a topic
   * may hold several of these. `divided` because the hairline under the band is the one
   * `divide-y` already draws between children; a second would make it 2px.
   */
  intro?: boolean;
}) {
  return (
    /* SOFT INSIDE, her house rule E of 17 September: one kind of line inside a card and one
       around it. This is the shared rows card, so it is the widest of the four sites. */
    <section className={cn("card divide-y divide-border-soft overflow-hidden p-0", className)}>
      {intro ? <SettingsIntroBand divided /> : null}
      {children}
    </section>
  );
}

export function SettingRow({
  label,
  hint,
  htmlFor,
  control,
  fixed,
  children,
  className,
}: {
  label: ReactNode;
  /** The line under the label. Her drawing puts it there on every row that needs one. */
  hint?: ReactNode;
  /** Ties the label to the control when the control is a single input. */
  htmlFor?: string;
  /** The control, on the right at desktop width and under the text on a narrow column. */
  control?: ReactNode;
  /** Why the control is read-only, when the hosting side fixes this setting (#2331): a line under
   *  the hint. The caller disables the control itself. */
  fixed?: ReactNode;
  /** Anything that belongs BELOW both, full width — a drop target, a chip list, a preview. */
  children?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("p-5", className)}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
        <div className="min-w-0">
          {htmlFor ? (
            <label htmlFor={htmlFor} className="text-sm text-text-primary">
              {label}
            </label>
          ) : (
            <p className="text-sm text-text-primary">{label}</p>
          )}
          {hint ? (
            <p className="mt-0.5 text-[11.5px] leading-[1.45] text-text-muted">{hint}</p>
          ) : null}
          {fixed ? (
            <p className="mt-0.5 text-[11.5px] leading-[1.45] text-text-muted">{fixed}</p>
          ) : null}
        </div>
        {control ? <div className="flex shrink-0 items-center gap-2">{control}</div> : null}
      </div>
      {children ? <div className="mt-3">{children}</div> : null}
    </div>
  );
}
