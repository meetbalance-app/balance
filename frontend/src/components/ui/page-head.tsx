"use client";

import { cn } from "@/lib/utils";

/**
 * THE SECOND BAND — one page head for every surface.
 *
 * Her deel 1: the top of a page is two bands. The brand bar carries the mark and the chrome and
 * is identical everywhere; this one carries what the page is about, and it lives INSIDE the page
 * container rather than in the bar. That placement is the whole reason it exists: the mark, the
 * eyebrow, the title and the first card end up on one left line, which is what makes the two bands
 * read as one masthead instead of two strips.
 *
 * THE ACTION SLOT IS SINGULAR, and that is a rule rather than a convenience. One control or one
 * status line, never both — her words. A head that can hold two things becomes a toolbar, and a
 * toolbar is what the first band already is.
 *
 * THE EYEBROW IS `label-micro` — 10.5px — AND IT USED TO BE `label-group` AT 9. Both are her
 * choices, and the second one corrects the first.
 *
 * Her first draft asked for 9.5px/.16em, which is neither of the two classes R28 knows, so she
 * took an existing class instead of adding a fourth row: 9px `label-group`. That reasoning was
 * right and the class was wrong, and she said so herself on 10 September 2026: *"Mijn keuze in
 * deel 1 was: verzin geen 9,5, gebruik een bestaande klasse. Die keuze was goed. Ik koos alleen de
 * verkeerde bestaande klasse."*
 *
 * WHAT DECIDES IT IS DURATION, her own test of 9 September: a label that stands there permanently
 * is 10.5px, one that appears over the work and goes away is 9px. A page head is the most
 * permanent thing a screen has. Her §2 for Budgets said 10.5 too, and that was the measurement
 * that put the question to her — the app said 9 on all eleven pages while her prose said 10.5.
 *
 * ELEVEN SCREENS MOVE AT ONCE AND THAT IS THE POINT: *"dat elf schermen tegelijk verschuiven is de
 * bedoeling"*. It is one change here rather than eleven, and `label-group` keeps every one of its
 * other sites — the kicker changes class, the class does not change size.
 *
 * The spacing is hers: 28px above the eyebrow, 24px under the title. It sits on this component
 * rather than on the page wrapper so all three pages cannot drift apart again.
 */
/**
 * THE GAP BETWEEN A PAGE HEAD AND THE FIRST THING UNDER IT, in one place.
 *
 * The owner's ruling of 12 September 2026: *"de kaart bovenin rapporten moet op exact dezelfde
 * hoogte starten als de kaarten bovenin de dashboard"*, and the same for Envelopes. Measured on
 * the running board, the first card sat at **198** on the dashboard, **211.7** on Reports and
 * **240.2** on Envelopes — three screens whose heads are identical to the pixel and whose first
 * card was not, because each one let its page rhythm decide: the dashboard's `space-y-4` gave 16,
 * Reports and Envelopes' `space-y-7` gave 28, and Help's first section brought its own 34.
 *
 * 16 IS THE DASHBOARD'S, because his ruling names it as the one the others must match.
 *
 * IT IS A CONSTANT AND NOT A CLASS ON `PageHead` for a reason worth stating: the head is the FIRST
 * child of a `space-y-*` container on every one of these screens, and `space-y` puts its margin on
 * the SECOND child — so a margin declared here would collapse against that one and lose. What the
 * screens do instead is take the head out of that rhythm (by making it and the block under it one
 * child) and spend this constant between them.
 */
export const AFTER_PAGE_HEAD = "mt-[16px]";

export function PageHead({
  eyebrow,
  title,
  sub,
  lead,
  action,
  actionOnTitle = false,
  className,
}: {
  /** Small caps above the title. A node, because the dashboard's is a live "day N of M". */
  eyebrow?: React.ReactNode;
  /** The page's subject. A node, because on the dashboard the title IS the period trigger. */
  title: React.ReactNode;
  /**
   * ONE control to the LEFT of the eyebrow and title — her panel 31b, and it exists for exactly
   * one case: the three wide settings topics fold the sidebar away, so the way back is the only
   * navigation on the screen and it was the smallest text on it. A round button anchored to the
   * title line is the weight that function has.
   *
   * It is deliberately not the action slot mirrored: the action belongs to the PAGE and yields
   * its width first; this belongs to the HEAD and never shrinks.
   */
  lead?: React.ReactNode;
  /** One line under the title, 13 and secondary: the question screen's "One answer files
   *  everything from that party." (her brief of 25 September 2026, §2). */
  sub?: React.ReactNode;
  /** ONE existing element, or nothing. Never two. */
  action?: React.ReactNode;
  /** The action on the title's baseline instead of the head's foot: her question screen puts Stop
   *  there, beside the title and above the line under it. */
  actionOnTitle?: boolean;
  className?: string;
}) {
  return (
    <div
      data-page-head
      className={cn(
        "flex justify-between gap-[28px] pb-[24px] pt-[28px]",
        actionOnTitle ? "items-baseline" : "items-end",
        className,
      )}
    >
      <div className="flex min-w-0 items-start gap-4">
        {lead}
        <div className="flex min-w-0 flex-col gap-[6px]">
          {eyebrow ? <div className="label-micro">{eyebrow}</div> : null}
          {/* 34px is hers and the serif is the app's. `text-wrap: balance` because a two-line page
          title breaking after one word is the shape she rejected on the help index. */}
          <div className="font-serif text-[34px] leading-[1.05] tracking-[-0.02em] text-text-primary [text-wrap:balance]">
            {title}
          </div>
          {sub ? <div className="text-[13px] text-text-secondary">{sub}</div> : null}
        </div>
      </div>
      {/* THE ACTION WIDTH GIVES WAY FIRST. Her last checklist line: at the narrowest desktop the
        title and the action may not run into each other, and the action is the one that yields.
        `min-w-0` on the title column plus `flex-none` here would do the opposite, so the action
        keeps its own shrink and the title keeps its balance. */}
      {action ? (
        <div
          className={cn("flex min-w-0 justify-end", actionOnTitle ? "items-baseline" : "items-end")}
        >
          {action}
        </div>
      ) : null}
    </div>
  );
}
