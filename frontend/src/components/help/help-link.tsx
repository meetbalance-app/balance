"use client";

import Link from "next/link";

import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";
import { HELP_CATALOGUE } from "@/lib/help/catalogue";
import { RowBook } from "@/components/ui/row-icons";

/**
 * The way into ONE help page from the screen it is about (#489).
 *
 * 26 of the 27 pages were linked from no screen at all: the corpus was reachable only through the
 * index, the in-help search and the command palette, all three of which ask the reader to already
 * know that an answer exists and roughly what it is called. A reader stuck on a consent screen
 * does not go looking for a table of contents; they look at the screen in front of them. That is
 * why this is a link on the screen and not another entrance to the index.
 *
 * THE LABEL IS GENERIC ON PURPOSE. The catalogue's titles come from the English markdown corpus
 * (`gen-help.mjs`), so putting one in the link would print English inside a Dutch or German UI.
 * The page id is asserted against the catalogue instead, so a typo is a failed build rather than
 * a link into the index — `/help?p=nonsense` renders the index, which looks like it worked.
 *
 * ONE SHAPE, AND IT IS THE ONE THE CHROME ROW ALREADY USES — the owner's ruling of 17 September
 * 2026: *"de help links moeten echt gestandaardiseerd worden en mooier dan nu het icoontje met de
 * tekst help en dan op random plaatsen waar ze nu worden gezet."*
 *
 * It was a 12px row reading "Help" beside a 14px book, and it appeared in a card head, in a card
 * body, under an error and beside a status pill — the same words printed in four different kinds
 * of place, competing with whatever stood next to them. The header's own way into the help has
 * been a 28px icon box with the name in `title`/`aria-label` since it was built; this is the same
 * anatomy at 24, which is the box `CardHeader` already reserves on the right of every card. So
 * the mark is the same wherever it lands, it is quiet next to a control, and the word is still
 * there for a pointer and for a screen reader.
 *
 * WHAT DID NOT CHANGE: the anchor and its href. `lib/help/day-one-links.test.tsx` renders six
 * screens and asserts the `a[href]` each one carries, and that is what makes this a change of
 * dress rather than a change of wiring.
 */
export function HelpLink({
  page,
  section,
  className,
  inline = false,
  label,
}: {
  page: string;
  /**
   * The section on that page, without the `#`.
   *
   * WITHOUT IT THE MARK LANDS ON THE TOP OF A LONG ARTICLE. `security` runs to eleven headings
   * and the app-lock mark dropped the reader above all of them, although `setting-app-lock` was
   * written for exactly that screen; `brokers-and-investments` documents three settings topics
   * and the investments mark was ambiguous between them. The help screen has landed on a
   * fragment since it was built (`help-screen.tsx` listens for `hashchange` and scrolls), so
   * this is wiring that already had a destination.
   *
   * `scripts/check_help_surfaces.py` owns the convention and the mapping: a settings surface is
   * documented under `{#setting-<key>}`, and `--list` prints which page holds each one.
   */
  section?: string;
  className?: string;
  /**
   * Set the mark in the sentence it ends, rather than beside a control.
   *
   * IT DROPS THE TYPE AND THE BOOK, and both for the same reason. The standing shape is a 12px
   * sans row with a 14px glyph — right where it stands next to a month picker, wrong inside a
   * 19px serif line, where it reads as a button that fell into a paragraph and the book sits a
   * third of a line high. Inline, the link inherits whatever the sentence is set in and says
   * what it is in words.
   *
   * A PROP RATHER THAN A CLASS, because `cn` here is plain concatenation and not tailwind-merge:
   * a caller passing `text-[19px]` gets BOTH that and `text-xs` in the attribute, and the
   * stylesheet's own order decides which wins. Measured on the review instance, `font-serif`
   * took and `text-[19px]` did not — the link came out 11.5px in Newsreader, which is neither
   * shape. Anything that has to REPLACE one of these classes has to be a branch, not an
   * override.
   */
  inline?: boolean;
  /**
   * The words of an inline link, when the sentence names the page — her Enable Banking line
   * (panel 2, 20 September 2026) ends in *"Balance een naam geven"*, the page's own name.
   *
   * THIS DOES NOT REOPEN THE CATALOGUE RULE ABOVE. A catalogue title is English and may not be
   * printed inside a Dutch UI; this is an app string from the caller's own `t()`, translated with
   * everything around it. Without it the inline link still says the generic word.
   */
  label?: string;
}) {
  const t = useT();

  if (process.env.NODE_ENV !== "production" && !HELP_CATALOGUE.some((e) => e.id === page)) {
    throw new Error(`HelpLink: no help page with id "${page}"`);
  }

  return (
    <Link
      href={section ? `/help?p=${page}#${section}` : `/help?p=${page}`}
      aria-label={t("helpLink.aria")}
      title={inline ? undefined : t("helpLink.aria")}
      className={cn(
        inline
          ? "underline decoration-border-strong decoration-1 underline-offset-[3px] transition-colors hover:text-text-primary"
          : /* R10b — no transition on a property that resolves from a theme var. */
            "grid h-[24px] w-[24px] flex-none place-items-center rounded-input text-text-muted hover:bg-bg-elevated hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
        className,
      )}
    >
      {inline ? (
        (label ?? t("helpLink.label"))
      ) : (
        /* The same glyph the chrome row uses, drawn on a 16 grid — see `row-icons`. */
        <RowBook size={16} strokeWidth={1.3} aria-hidden />
      )}
    </Link>
  );
}
