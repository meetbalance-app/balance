"use client";

import { useT } from "@/lib/i18n/context";
import type { ReportWidgetQuestion, ReportWidgetScope } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * What this block counted, on the block (#688, her choice `1f`).
 *
 * Two blocks that look identical can count different rows, and until now nothing on any screen said
 * so. That is not a hypothetical: a credit-card repayment was counted as income for eight months
 * because the builder and the dashboard used different definitions of the same word, and the
 * difference was invisible on both (#642, #670).
 *
 * HER RULING ON THE FORM, and both halves are load-bearing. A CHIP beside the title, not a line of
 * its own — a whole line per block buys the reader the same fact at ten times the cost. And never
 * hover-only: "dat verdwijnt precies voor wie alleen meekijkt — dat is hoe de creditcard-aflossing
 * acht maanden onopgemerkt bleef". So the name is in the text, and only the longer definition is in
 * the `title`.
 *
 * `scope === null` IS NOT "everything". `net_worth_history`, `investment_value_history` and
 * `balance_statement` read no transaction at all, and the backend says in its own comment that null
 * must render as "not a transaction figure", never as a coverage claim. A reader who takes an
 * unlabelled block for an unrestricted one has been told the opposite of the truth.
 */
export function ScopeChip({
  scope,
  leftOut,
  written,
  small,
  className,
}: {
  scope?: ReportWidgetScope | null;
  /**
   * WHAT THE BLOCK'S TWO EXCLUSION NETS DROPPED IN ITS WINDOW (her answer of 24 September): the
   * word after the scope says "categories excluded", "single bookings excluded" or both — and
   * only when it is true of this block, so it is the server's per-window answer, never inferred
   * from the scope's name.
   */
  leftOut?: ReportWidgetQuestion["left_out"];
  /**
   * A THIRTEENTH VALUE, for the one block that reads no data at all — the note (§22).
   *
   * It is not a scope and it must not borrow one: `null` here already means "this figure reads no
   * transactions", which is a claim about a COMPUTED figure. A sentence somebody typed is a
   * different thing again, and the chip is where a reader already looks to find out where a block's
   * content came from. One word, in the form she chose for the other twelve.
   */
  written?: boolean;
  /** The library row's size: 9px rather than the block's 10.5px. Same word, quieter place. */
  small?: boolean;
  className?: string;
}) {
  const t = useT();
  const name = scope?.name;
  const known = name === "cashflow" || name === "spend" || name === "activity";

  /* An unknown name is not silently dropped: an older client meeting a newer backend must say that
     it does not recognise the scope rather than imply there is none. That is why `name` is a plain
     string on the wire in the first place. */
  const key = written ? "written" : scope == null ? "none" : known ? name : "unknown";
  const label = t(`reports.builderUi.scope.${key}` as never);
  const leftOutKey =
    leftOut?.categories && leftOut.single_bookings
      ? "both"
      : leftOut?.categories
        ? "categories"
        : leftOut?.single_bookings
          ? "singleBookings"
          : null;
  const suffix = leftOutKey ? t(`reports.builderUi.scopeLeftOut.${leftOutKey}` as never) : null;
  const detail = t(`reports.builderUi.scopeDetail.${key}` as never);
  // A no-break space before the dot: a line never begins with it, it stays after the word.
  const text = suffix ? `${label}\u00a0· ${suffix}` : label;

  return (
    <span
      data-scope-chip={key}
      title={detail}
      className={cn(
        /* NO BOX. Measured against her markup on 31 August, on both surfaces that carry this word:
           beside a block title it is `font-size:10.5px; letter-spacing:.1em; text-transform:
           uppercase; color:var(--c-text-muted); font-weight:600` and in a library row the same at
           9px — a bare micro-label in the text, never a tag. Ours drew a 1px --c-border-strong
           hairline at radius 4 with padding, which is a chip; twelve of them on a sheet read as
           twelve small buttons on a printed page.

           `label-micro` and `label-group` are the two rungs of exactly that label, so the size,
           tracking, case, weight and ink all come from the design system rather than from here. */
        small ? "label-group" : "label-micro",
        /* THE STAMP NEVER WIDENS ITS BLOCK (her answer of 24 September, R8). It is one flex item
           in a wrapping head: when it does not fit beside the title it moves WHOLE to its own
           line — never split across the two — and only on that line, if it still does not fit,
           does it wrap between words like ordinary text. `min-w-0` lets it shrink to the
           block on its own line instead of pushing the block wider. A word wider than the block
           breaks at the soft hyphen the message file carries for it (AUSGE-/SCHLOSSEN); a word
           from a later translation that carries none breaks anywhere rather than run past the
           block — the safety net; a word that reaches it needs a soft hyphen of its own. */
        "min-w-0 max-w-full [overflow-wrap:anywhere]",
        className,
      )}
    >
      {/* A WORD WITH A SOFT HYPHEN GOES WHOLE FIRST (her answer of 24 September). Left as text,
          the browser breaks at the U+00AD wherever the line runs out there, so AUSGE- / SCHLOSSEN
          at 420 px where the word fits whole on the next line. In its own inline-block the word
          cannot be split across two lines of the stamp: it moves to the next line as one, and only
          when it is wider than the block does `max-w-full` hold the box to the block's width, so
          it breaks INSIDE, at its hyphen. Only such words get the box; the rest is plain text. */}
      {text.split(/( )/).map((part, i) =>
        part.includes("\u00ad") ? (
          <span key={i} className="inline-block max-w-full">
            {part}
          </span>
        ) : (
          part
        ),
      )}
    </span>
  );
}
