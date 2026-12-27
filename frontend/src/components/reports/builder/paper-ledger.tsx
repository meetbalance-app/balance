"use client";

/**
 * HER ONE UNIT: a name on the left, an amount against a shared right edge.
 *
 * This is the object the sheet was missing, and its absence is the reason four rounds of
 * measurement could not explain why the built screen looked like a mess. Her page uses this one
 * shape three times at three scales — the Bron/Bestemming lists with `Totaal in`, the legend under
 * the bar chart with `Netto`, and the legend beside the donut with its percentage column — so
 * every figure on her sheet lands on one of two invisible right-hand edges and the eye can read a
 * column of digits like a receipt.
 *
 * WHY IT COULD NOT BE MEASURED INTO EXISTENCE. A property-pair comparison can only see something
 * that exists on both sides. We had turned the same content into charts: nine amounts floating at
 * nine heights above nine bars. There was no amount column of ours to measure against hers, so no
 * measurement could find it. The owner found it by looking at the two pictures.
 *
 * THE CONSEQUENCE THAT MAKES IT WORTH A COMPONENT: the right edge is only shared if every list on
 * the page is built by the same thing. A second implementation of "label left, amount right" is a
 * second right edge.
 */

import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

import { figureFace } from "./figure-face";

export interface LedgerRow {
  /** Identity, not text — the same entity keeps its row across locales and periods. */
  key: string;
  label: string;
  /** Already formatted, by the one formatter the rest of the sheet uses. */
  value: string;
  /** A colour key beside the name, for a list that belongs to a drawing. */
  swatch?: ReactNode;
  /** A row that is not spending: set apart by a rule above it and its own ink. */
  apart?: boolean;
  tone?: "default" | "transfer" | "muted";
  /* THE FIGURES A TEST CAN READ WITHOUT PARSING A FORMATTED STRING. Every wrong number the flow
     ever shipped was a wrong number in a correctly formatted sentence, so the machine-readable
     copy travels with the row rather than being re-derived from the text. */
  attrs?: Record<string, string | number>;
  valueAttrs?: Record<string, string | number>;
}

export function PaperLedger({
  head,
  rows,
  total,
  caption,
  className,
  dense = false,
}: {
  /** The small-caps column head — her `BRON` / `BESTEMMING`. */
  head?: string | null;
  rows: LedgerRow[];
  /** The bold line under a rule that closes the column. */
  total?: { label: string; value: string } | null;
  /** One quiet sentence under the column — her "Aandeel van € 2.910,00 uitgaven". */
  caption?: ReactNode;
  className?: string;
  /**
   * A LEGEND UNDER A DRAWING, WHICH IS THE SAME UNIT ONE RUNG DOWN.
   *
   * Measured off her markup, both uses, on 1 September: a list that IS the block runs at 12,5px
   * with the NAME in the reading ink and the amount beside it quieter; a list that captions a
   * drawing runs at 10,5px with that relationship inverted, because there the name is already in
   * the picture and the figure is the thing the legend adds. Ours ran both at 11,5 — a rung that
   * belongs to neither — with her flow ledger's inks the wrong way round, so the amounts shouted
   * down the names they belong to.
   */
  dense?: boolean;
}) {
  if (rows.length === 0 && !total) return null;
  const size = dense ? "text-[10.5px]" : "text-[12.5px]";
  return (
    <div data-paper-ledger className={cn("min-w-0", className)}>
      {head ? <p className="label-micro mb-[9px]">{head}</p> : null}
      {/* HER RHYTHM, OFF HER MARKUP: the destination column is `display:flex; flex-direction:
          column; gap:6px` with 12,5px rows on the font's own line-height. Ours ran 7 and 1.35, so
          every row was 25px against her 21 — four pixels each, and on an eight-row ledger that is
          a third of a grid row of paper spent on nothing. Measured on the pair: her BESTEMMING list
          closes 33px above ours with the same eight rows in it. */}
      <div className={cn("flex flex-col", dense ? "gap-[5px]" : "gap-[6px]")}>
        {rows.map((row) => (
          <div
            key={row.key}
            data-ledger-row={row.key}
            {...row.attrs}
            className={cn(
              /* 1,25 RATHER THAN HER BARE DEFAULT. Hers is whatever the face gives (~1,2), which
                 is right for rows that never wrap — and section 26.5 makes wrapping the normal
                 case for a long category name, where 1,2 sets the two lines almost touching.
                 A twentieth of a line back, and the ledger still closes where hers does. */
              "grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-3 leading-[1.25]",
              size,
              /* HER §26.1 SET-ASIDE ROW. Money that stayed in the household is not a spending row,
                 so it is separated by a rule rather than by being the last item in the list. */
              row.apart && "mt-[6px] border-t border-border-soft pt-[7px]",
            )}
          >
            <span
              className={cn(
                /* IT WRAPS, IT DOES NOT CLIP (§26.5): "op papier wordt nooit afgekapt". A name in
                   this column stands nowhere else on the sheet, so an ellipsis here is a promise
                   the page cannot keep. */
                "flex min-w-0 items-baseline gap-[7px] break-words",
                row.tone === "transfer"
                  ? "text-text-primary"
                  : row.tone === "muted"
                    ? "text-text-muted"
                    : dense
                      ? "text-text-secondary"
                      : "text-text-primary",
              )}
            >
              {row.swatch}
              <span className="min-w-0">{row.label}</span>
            </span>
            <span
              data-ledger-value
              {...row.valueAttrs}
              className={cn(
                "tabular whitespace-nowrap text-right",
                /* HER F13: the not-measured mark is not a figure, so it does not take the amount
                   face — `figureFace` hands `num` to a figure and the muted ink to the mark. The
                   right edge is the column's and stays under both. */
                figureFace(
                  row.value,
                  row.tone === "transfer"
                    ? "text-transfer"
                    : dense
                      ? "text-text-primary"
                      : "text-text-secondary",
                ),
              )}
            >
              {row.value}
            </span>
          </div>
        ))}
      </div>
      {total ? (
        <div
          data-ledger-total
          className={cn(
            "mt-[7px] grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-3 border-t border-border-soft pt-[7px] leading-[1.35]",
            size,
          )}
        >
          <span className="font-semibold text-text-primary">{total.label}</span>
          <span
            data-ledger-value
            className={cn("tabular whitespace-nowrap text-right", figureFace(total.value))}
          >
            {total.value}
          </span>
        </div>
      ) : null}
      {caption ? (
        <p className="mt-[9px] text-[10.5px] leading-[1.45] text-text-muted">{caption}</p>
      ) : null}
    </div>
  );
}
