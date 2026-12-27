"use client";

/**
 * A chart, its legend, and the DOM relationship her §25 asks for between the two.
 *
 *   "figure per grafiek, met de legenda als figcaption"
 *
 * and the reason, which is hers and is the whole argument for building this rather than adding an
 * `aria-label`: a chart gets NO separate alternative text, because "de legenda draagt op papier al
 * elke reeks met zijn waarde, en diezelfde tekst is het bijschrift — zo kunnen ze niet uit elkaar
 * lopen." Two texts drift; one text cannot.
 *
 * WHY THE CHART LIBRARY'S OWN LEGEND COULD NOT DO THIS. It renders inside the chart's own wrapper,
 * so it is a sibling of the SVG rather than the caption of the figure, and it draws a series NAME
 * with no room for the series' figure. Both halves of her rule fail on it, and only one of them is
 * visible on screen.
 *
 * THE CAPTION IS HER LEDGER, NOT A RUN OF TEXT. It used to be a wrapping row of
 * `swatch label value` triples, which reads as a sentence and puts every figure at a different x.
 * On her sheet the legend under a chart is the SAME object as the lists that are not under a
 * chart — label left, amount against the column's right edge, closed by a total — because for her
 * "a chart is not a different kind of object from a list". That is what puts every figure on the
 * page on one of two invisible rails.
 *
 * AND A CHART IS NEVER WIDER THAN HALF THE SHEET. On a full-row block the drawing takes the left
 * half and the ledger the right, so a picture never breaks the text grid; on a half-row block the
 * drawing sits above its ledger, which is how she draws `Inkomsten vs uitgaven`.
 */

import { cn } from "@/lib/utils";
import type { CategoryTexture } from "@/lib/colors";
import { CategorySwatch } from "@/components/charts/category-texture";

import { PaperLedger, type LedgerRow } from "./paper-ledger";
import type { LegendSeries } from "./series-legend";

export function ChartFigure({
  className,
  legend,
  formatValue,
  colorOf,
  textureOf,
  texturePrefix,
  total,
  children,
}: {
  className?: string;
  legend: LegendSeries[];
  /** The one formatter the rest of the sheet uses, so a legend figure and a table cell agree. */
  formatValue: (key: string, value: number | null) => string;
  colorOf: (key: string) => string;
  /** HER SECOND CHANNEL (§12): the legend mark carries the same texture as the mark it names, or it
   *  keys to the wrong series on a page printed in black and white. Omitted where the drawing has
   *  no texture to carry — a stroke cannot hold a pattern — and then the swatch is a flat tone. */
  textureOf?: (key: string) => CategoryTexture;
  /** The chart's own SVG pattern namespace, so the swatch reuses the chart's `<defs>` ids. */
  texturePrefix?: string;
  /** The line that closes the column — her `Netto` under the income-versus-expense chart. */
  total?: { label: string; value: string } | null;
  children: React.ReactNode;
}) {
  const rows: LedgerRow[] = legend.map((entry) => ({
    key: entry.key,
    label: entry.label,
    value: formatValue(entry.key, entry.value),
    /* HER LEGENDABLOKJE, AND ITS SIZE IS A RULE RATHER THAN A TASTE (§12): "Legendablokjes dragen
       dezelfde textuur als het vlak, en zijn 10px (bij 7px leest een arcering niet)." Ours was a
       9px square with no ring; the donut's, one file over, was an 8px CIRCLE — so one page carried
       two different marks for the same job and neither was hers. The inset hairline is what keeps
       a pale tone from dissolving into the paper it sits on — and it is R3b, on EVERY chip, in her
       words: "elke categoriestip krijgt inset 0 0 0 1px var(--hair). Dan is de vorm in elk thema
       afgebakend, ongeacht de tint." Her sheet draws it round the flat, the hatched and the
       stippled block alike, and the paper says why it is not keyed on 3:1: `--c4` flat stands at
       1.48:1 on it, and a textured chip is mostly paper whatever tone it holds (`--c2`/hatch
       2.31:1, `--c1`/stipple 1.99:1, at the coverage `check-palette.mjs` measures with). The flat
       `<span>` below carries the hairline as that shadow. This branch is an SVG, and CSS paints an
       inset shadow BENEATH the element's content, the reason one never shows on an `<img>` — an
       opaque rect would cover it. So here the same hairline is a 1px stroke on the rect, which
       `CategorySwatch` insets so the block stays 10px. */
    swatch: textureOf ? (
      <CategorySwatch
        idPrefix={texturePrefix ?? "chart-legend"}
        id={entry.key}
        color={colorOf(entry.key)}
        texture={textureOf(entry.key)}
        size={10}
        radius={2}
        stroke="var(--hair)"
        strokeWidth={1}
        className="flex-none translate-y-[1px]"
      />
    ) : (
      <span
        aria-hidden
        className="inline-block h-[10px] w-[10px] flex-none translate-y-[1px] rounded-[2px] shadow-[inset_0_0_0_1px_var(--hair)]"
        style={{ background: colorOf(entry.key) }}
      />
    ),
  }));

  return (
    /* THE LAYOUT IS THE BOX'S DECISION, NOT THIS COMPONENT'S. `data-chart-aside` is the hook a
       container query in globals.css uses: past 460px of block width — a full row on an A4 — the
       drawing and its ledger stand side by side, and below it they stack. The same widget renders
       on the canvas, in the PDF and in a 74px shelf tile, and only the box knows which. */
    <figure data-chart-aside className={cn("m-0 flex h-full flex-col", className)}>
      {/* A FLEX COLUMN, and this line is a repair rather than a tidy-up. Every generic chart passes
          its `ResponsiveContainer` inside a child that asks for `flex-1`, and this box was a plain
          block — so that child resolved to `height: auto`, the container asked for 100% of nothing,
          and recharts drew an empty box. Measured on :3010 on 1 September: `.recharts-wrapper`
          absent and the inner div 312x0 inside a parent 312x214. It has been true for every bar,
          line, area, radar and scatter block on the sheet; only the donut escaped it, because the
          donut builds its own figure and puts the container one level higher. */}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">{children}</div>
      {rows.length > 0 && (
        <figcaption data-chart-legend className="mt-3 min-w-0">
          <PaperLedger rows={rows} total={total ?? null} dense />
        </figcaption>
      )}
    </figure>
  );
}
