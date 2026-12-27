"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { FIGURES } from "@/components/help/figures";
import type { HelpBlock, HelpSpan } from "@/lib/help";
import { cn } from "@/lib/utils";

/**
 * Draw the help corpus with the app's own tokens.
 *
 * WHY A RENDERER AND NOT A MARKDOWN LIBRARY. The blocks arriving here are already parsed — the
 * generator did that at build time — so this file only has to decide what each block LOOKS like.
 * That keeps the type scale, the rules and the callout colours in the design system rather than
 * in a library's defaults, and it costs no dependency on a box whose build heap is capped.
 *
 * TITLES ARE SERIF because every other title in this app is: dialogs, side panels and card heads
 * all set `font-serif`. Help is a reading surface, not a new visual world.
 *
 * EMPHASIS IS WEIGHT, NOT SLANT. The reading face, Instrument Sans, is loaded with no italic
 * (Newsreader carries one only for the Insights page's serif lines), so an `<em>` here would be
 * synthesised by the browser. A faux oblique is worse than the emphasis it carries, so `*text*`
 * renders as the reading ink at medium weight and keeps the `<em>` element for screen readers.
 */

function Spans({ spans }: { spans: HelpSpan[] }) {
  return (
    <>
      {spans.map((span, index) => {
        const key = `${span.t}-${index}`;
        if (span.t === "strong") {
          return (
            <strong key={key} className="font-semibold text-text-primary">
              {span.v}
            </strong>
          );
        }
        if (span.t === "em") {
          return (
            <em key={key} className="font-medium not-italic text-text-primary">
              {span.v}
            </em>
          );
        }
        if (span.t === "code") {
          return (
            <code
              key={key}
              className="rounded-[4px] bg-bg-elevated px-[5px] py-[1px] font-mono text-[0.86em] text-text-primary"
            >
              {span.v}
            </code>
          );
        }
        if (span.t === "link") {
          const external = /^https?:/.test(span.href);
          if (external) {
            return (
              <a
                key={key}
                href={span.href}
                target="_blank"
                rel="noreferrer noopener"
                className="text-accent-text underline decoration-border-strong underline-offset-2 hover:decoration-current"
              >
                {span.v}
              </a>
            );
          }
          return (
            <Link
              key={key}
              href={span.href}
              className="text-accent-text underline decoration-border-strong underline-offset-2 hover:decoration-current"
            >
              {span.v}
            </Link>
          );
        }
        return <span key={key}>{span.v}</span>;
      })}
    </>
  );
}

/**
 * The three callout tones, and each one earns its place.
 *
 * `key` is the summary a reader can leave with — it opens a page and repeats nothing.
 * `warn` is a consequence that is SILENT in the product, which is the only thing worth colouring.
 * `note` is an aside that does not change what the reader should do.
 */
const CALLOUT_NOTE = { rule: "border-l-border-strong", label: "text-text-secondary" };

const CALLOUT_TONE: Record<string, { rule: string; label: string }> = {
  key: { rule: "border-l-accent", label: "text-accent-text" },
  warn: { rule: "border-l-warn", label: "text-warn" },
  note: CALLOUT_NOTE,
};

/**
 * Does this cell hold a long token that has no business dictating its column's width?
 *
 * LENGTH ALONE CANNOT DECIDE IT, measured on the configuration reference: the longest variable
 * name there is 32 characters (`SESSION_ABSOLUTE_TIMEOUT_MINUTES`) and one of the values that
 * must wrap is 29 (`https://api.enablebanking.com`), so any threshold between them breaks a name
 * or spares a URL. What separates them is shape, not size — an environment variable is
 * `[A-Za-z0-9_]` and a URL or a path is not. A name is never broken; a path is.
 */
function hasUnbreakableToken(spans: HelpSpan[]): boolean {
  return spans
    .flatMap((span) => span.v.split(/\s+/))
    .some((token) => token.length > 24 && /[^A-Za-z0-9_]/.test(token));
}

function Block({ block }: { block: HelpBlock }): ReactNode {
  if (block.type === "heading") {
    // A section opens with a hairline above it rather than a rule under the words: the line
    // separates what came before, and the heading then belongs to what follows it.
    if (block.level === 2) {
      return (
        <h2
          id={block.id}
          /* BACK TO 42, her ruling of 23 August. Deel 2 asked for "26px above every ## instead of
             10"; measured, this file had 42 above the rule and 22 more between the rule and the
             words, so 26 was a REDUCTION where the sentence described an increase — the 10 came
             from her drawing and not from the app. Built as written first and reported with the
             measurement, which is what let her put it back in one line instead of finding it on a
             screen months later. */
          className="mt-[42px] scroll-mt-24 border-t border-border-soft pt-[22px] font-serif text-[23px] leading-[1.2] text-text-primary [text-wrap:balance]"
        >
          <Spans spans={block.text} />
        </h2>
      );
    }
    return (
      <h3
        id={block.id}
        className="mt-[26px] scroll-mt-24 text-[17px] font-semibold leading-[1.35] text-text-primary [text-wrap:balance]"
      >
        <Spans spans={block.text} />
      </h3>
    );
  }

  if (block.type === "paragraph") {
    return (
      <p
        className={cn(
          "mt-[14px] max-w-[68ch]",
          /* THE OPENING PARAGRAPH IS 17, her figure — it was 19. Worth recording because her
             number is the one that fits the system: R23's ladder runs 10.5 · 11.5 · 13 · 17 · 23 ·
             30 · 40, so 17 is on it and 19 never was. */
          block.lede
            ? "font-serif text-[17px] leading-[1.5] text-text-secondary"
            : "text-[17px] leading-[1.65] text-text-secondary",
        )}
      >
        <Spans spans={block.text} />
      </p>
    );
  }

  if (block.type === "list") {
    const Tag = block.ordered ? "ol" : "ul";
    return (
      <Tag
        className={cn(
          "mt-[14px] max-w-[68ch] space-y-[7px] pl-[22px] text-[17px] leading-[1.65] text-text-secondary",
          block.ordered ? "list-decimal" : "list-disc",
          "marker:text-text-subtle",
        )}
      >
        {block.items.map((item, index) => (
          <li key={index} className="pl-[3px]">
            <Spans spans={item} />
          </li>
        ))}
      </Tag>
    );
  }

  if (block.type === "quote") {
    // Reserved for text the APP itself shows. Quoting it verbatim is what keeps the screen and
    // the page from drifting apart, so it is given a treatment that reads as a quotation of the
    // product rather than as the writer's own emphasis.
    return (
      <blockquote className="mt-[16px] max-w-[64ch] border-l-2 border-border-strong bg-bg-tint py-[10px] pl-[14px] pr-[12px] text-[13px] leading-[1.55] text-text-primary">
        <Spans spans={block.text} />
      </blockquote>
    );
  }

  if (block.type === "table") {
    return (
      <div className="mt-[18px] max-w-full overflow-x-auto rounded-card border border-border">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr>
              {block.head.map((cell, index) => (
                <th
                  key={index}
                  scope="col"
                  className="label-micro border-b border-border bg-bg-elevated px-[14px] py-[9px] text-left align-bottom"
                >
                  <Spans spans={cell} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {block.rows.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {row.map((cell, cellIndex) => (
                  <td
                    key={cellIndex}
                    className={cn(
                      "border-b border-border-soft px-[14px] py-[10px] align-top leading-[1.5] text-text-secondary last:border-b-0",
                      // Only cells holding a genuinely unbreakable token, and the narrowness of
                      // the rule is the finding. `overflow-wrap: anywhere` is the one value that
                      // counts toward MIN-CONTENT width, which is what stops a 42-character
                      // callback URL from claiming 350px and squeezing the description beside it
                      // into a ribbon. Applied to every cell it does the opposite damage:
                      // min-content drops to one character and the browser then breaks
                      // `APP_VERSION` across two lines and `bool` after `boo`. Measured, both
                      // ways. So it is decided per cell — see `hasUnbreakableToken`. Prose wraps
                      // at its own spaces and never qualifies.
                      hasUnbreakableToken(cell) && "[overflow-wrap:anywhere]",
                    )}
                  >
                    <Spans spans={cell} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (block.type === "figure") {
    const Figure = FIGURES[block.id];
    /* A MISSING DRAWING DRAWS NOTHING, and that is the safe half of a check that lives upstream:
       `gen-help.mjs` refuses to generate a corpus naming a figure this registry does not hold, so
       reaching this branch means the two went out of step after generation. Rendering null is
       then better than throwing on a help page — the page a reader opens when something is wrong
       is the last page that should crash. */
    if (!Figure) return null;
    return (
      /* 68ch like the prose, so the drawing sits in the same column and not in a wider one of its
         own; `mt-[24px]` is the paragraph's 14 plus the air a picture needs to stop reading as
         part of the sentence above it. The figure sizes itself from its viewBox (the component
         carries `h-auto w-full`), so a narrow window scales it rather than clipping it.
         AND NEVER WIDER THAN 700, her maximum (B8, 24 September 2026): every drawing is drawn on a
         700-wide viewBox, and 68ch of the prose is about 716 — so `w-full` scaled each one up and
         every label with it. Capped here, a drawing is at most the size it was drawn at. */
      <div className="mt-[24px] max-w-[min(68ch,700px)]">
        <Figure />
      </div>
    );
  }

  const tone = CALLOUT_TONE[block.variant] ?? CALLOUT_NOTE;
  return (
    <aside
      className={cn(
        "mt-[20px] max-w-[68ch] rounded-r-card border border-l-[3px] border-border bg-bg-surface px-[20px] pb-[16px] pt-[15px]",
        tone.rule,
      )}
    >
      {block.title ? <p className={cn("label-micro", tone.label)}>{block.title}</p> : null}
      <div className={cn(block.title && "-mt-[6px]")}>
        {block.blocks.map((child, index) => (
          <Block key={index} block={child} />
        ))}
      </div>
    </aside>
  );
}

export function HelpBlocks({ blocks }: { blocks: HelpBlock[] }) {
  return (
    <>
      {blocks.map((block, index) => (
        <Block key={index} block={block} />
      ))}
    </>
  );
}
