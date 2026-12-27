"use client";

/**
 * A PORTRAIT OF A REPORT, drawn to fit a shelf tile — not the real block shrunk until it breaks.
 *
 * WHAT THIS REPLACES AND WHY. The shelf mounted the real renderer at 74px and let the box crop
 * whatever did not fit. Seen beside her drawing: an amount ending as "€ 1", a table row sliced
 * through the middle, a column header cut off at "Bedrag", and — because four of our templates lead
 * with the same kind of block — four tiles that looked identical. Her five tiles are five different
 * shapes, and you can tell her five reports apart without reading a word.
 *
 * SHE REPEATS THE FRAME AND VARIES THE CONTENT; WE DID THE OPPOSITE. The cell is fixed: one tile of
 * one height, then the name, then two lines, then the count, then a hairline. Inside it the only
 * thing that changes is the picture, and the picture is a portrait of what that report IS.
 *
 * THE FIGURES ARE THE READER'S OWN, as her `3f` and #688 require — that is not what was wrong. What
 * was wrong is that they arrived through a component sized for a page. Here the shape is chosen for
 * the tile first and then given the real numbers, so nothing can be cut off: a name may end in an
 * ellipsis because the same name stands in full one line below, and an AMOUNT never does.
 *
 * SVG RATHER THAN THE CHART LIBRARY. A chart component in a 74px box has axes, margins and a
 * responsive container that resolves to nothing when its parent has no height — which is exactly
 * the failure that left the sheet's own charts empty for weeks. Three primitives, no measurement,
 * no dependency.
 */

import { cn, formatEur } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";

import { dimensionCellLabel } from "./dimension-cell-label";
import { blockEmptySentence } from "./report-block-notice";

const TILE_H = 74;

function numberOf(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

/** The reader's own rows, reduced to what a tile can hold: a name and a figure. */
type Pair = { label: string; value: number; outgoing: boolean };

function pairsOf(
  widget: ReportTemplateWidget,
  resolved: ReportResolvedWidget | undefined,
  t: (key: string, vars?: Record<string, string | number>) => string,
): Pair[] {
  const rows = resolved?.dataset ?? [];
  const dimension = widget.datasource?.dimensions?.[0];
  const metric = widget.datasource?.metrics?.[0];
  if (!metric) return [];
  const out: Pair[] = [];
  for (const row of rows) {
    const value = numberOf(row[metric]);
    if (value === null) continue;
    /* THE SHEET'S SPELLING OF THE CELL (#1683): the planner's `Income`, `Drawdown` and
       `Uncategorized` stood on a Dutch shelf in English, beside a sheet that translated them. */
    const label = dimension && row[dimension] != null ? dimensionCellLabel(row, dimension, t) : "";
    /* WHICH WAY THE MONEY WENT, from the row and never from its place (#1682): a statement names
       its group, a signed amount carries its direction, and an `expense` metric is money out. */
    const group = row.group;
    const outgoing =
      group === "expense" ? true : group === "income" ? false : value < 0 || metric === "expense";
    out.push({ label, value: Math.abs(value), outgoing });
  }
  return out;
}

function Sparkline({ values }: { values: number[] }) {
  const top = Math.max(...values, 1);
  const low = Math.min(...values, 0);
  const span = top - low || 1;
  const step = values.length > 1 ? 100 / (values.length - 1) : 100;
  const path = values
    .map(
      (value, index) =>
        `${index === 0 ? "M" : "L"}${(index * step).toFixed(2)},${(34 - ((value - low) / span) * 30).toFixed(2)}`,
    )
    .join(" ");
  return (
    <svg viewBox="0 0 100 38" preserveAspectRatio="none" className="h-[38px] w-full" aria-hidden>
      <path
        d={path}
        fill="none"
        stroke="rgb(var(--c-income))"
        strokeWidth="1.6"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

function MiniBars({ bars }: { bars: Pair[] }) {
  /* FOUR BARS AT 13px, HERS. Her `Winst & verlies` tile draws four wide bars with air between
     them; ours drew six thin ones clustered at the left of a 190px tile, which reads as a fragment
     of a chart rather than as a portrait of one. */
  const shown = bars.slice(0, 4);
  const top = Math.max(...shown.map((bar) => bar.value), 1);
  return (
    <div className="flex h-[38px] items-end gap-[9px]">
      {shown.map((bar, index) => (
        <span
          key={index}
          className={cn(
            "w-[13px] flex-none rounded-t-[2px]",
            bar.outgoing ? "bg-expense" : "bg-income",
          )}
          style={{ height: `${Math.max(6, (bar.value / top) * 38)}px` }}
        />
      ))}
    </div>
  );
}

function MiniDonut({ values }: { values: number[] }) {
  const shown = values.slice(0, 5);
  const whole = shown.reduce((sum, value) => sum + value, 0) || 1;
  const circumference = 2 * Math.PI * 13;
  let offset = 0;
  const tones = [
    "var(--c-income)",
    "var(--c-warn)",
    "var(--c-transfer)",
    "var(--c-expense-text)",
    "var(--c-text-muted)",
  ];
  return (
    <svg viewBox="0 0 34 34" className="h-[38px] w-[38px] flex-none" aria-hidden>
      {shown.map((value, index) => {
        const length = (value / whole) * circumference;
        const dash = `${length} ${circumference - length}`;
        const node = (
          <circle
            key={index}
            cx="17"
            cy="17"
            r="13"
            fill="none"
            stroke={`rgb(${tones[index % tones.length]})`}
            strokeWidth="7"
            strokeDasharray={dash}
            strokeDashoffset={-offset}
            transform="rotate(-90 17 17)"
          />
        );
        offset += length;
        return node;
      })}
    </svg>
  );
}

export function TemplatePortrait({
  widget,
  resolved,
  previewId,
}: {
  widget: ReportTemplateWidget;
  resolved?: ReportResolvedWidget;
  /** The row's own id. The shape changed; the thing a test points at did not. */
  previewId?: string;
}) {
  const t = useT();
  const pairs = pairsOf(widget, resolved, t);
  const values = pairs.map((pair) => pair.value);
  const type = widget.type;
  /* THE PLANNER'S OWN REASON, never a guess: an empty period, an unreachable source, an exclusion
     by the filter and a deleted account are four different sentences, and the tile says whichever
     one the block on the sheet would say. */
  const emptySentence = blockEmptySentence(resolved?.empty_reason ?? "no_rows", t);

  const ledger = (rows: Array<{ label: string; value: number }>) => (
    <div className="flex w-full flex-col gap-[6px]">
      {rows.map((row, index) => (
        <div key={index} className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-3">
          {/* THE NAME MAY END IN AN ELLIPSIS AND THE AMOUNT NEVER MAY. The name stands in full one
              line under this tile; the figure stands nowhere else, and a figure cut to "€ 1" is
              what this component exists to stop. */}
          <span className="truncate text-[10.5px] text-text-secondary">{row.label}</span>
          {/* SANS AT THIS SIZE, NOT THE SERIF. R21 puts the money face on 11.5px and up; below it
              Newsreader's figures lose the width that makes a column line up, so `check-caption-
              figures.mjs` refuses the pairing. `tabular-nums` still gives the column its rail. */}
          <span className="tabular-nums whitespace-nowrap text-[10.5px] text-text-primary">
            {formatEur(row.value, "exact")}
          </span>
        </div>
      ))}
    </div>
  );

  const body = (() => {
    /* HER OWN CORRECTION, THE HALF THAT WAS NOT BUILT: the row carries "dezelfde component als het
       canvas MET DEZELFDE WEIGERING EN LEGE TOESTAND" (§4 of `ANTWOORD-bouwerscherm-vorm.md`).
       Returning `null` gave a row with a name, a description, two counts and a hole where every
       other row has a picture — measured on the running shelf, `Beleggingsallocatie` was the one
       of fourteen whose leading block reads a source this ledger has nothing in.

       This is not the placeholder coming back. A placeholder invents a shape; this says, in the
       tile, the same thing the block would say on the sheet. */
    if (pairs.length === 0) {
      return (
        <span className="w-full truncate text-center text-[10.5px] text-text-muted">
          {emptySentence}
        </span>
      );
    }
    if (type === "line" || type === "area" || type === "sparkline")
      return <Sparkline values={values} />;
    if (type === "bar" || type === "stacked_bar" || type === "scatter")
      return <MiniBars bars={pairs} />;
    if (type === "pie" || type === "radar") {
      const whole = values.reduce((sum, value) => sum + value, 0) || 1;
      const first = pairs[0]!;
      return (
        <div className="flex w-full items-center gap-3">
          <MiniDonut values={values} />
          <span className="min-w-0 truncate text-[10.5px] text-text-secondary">
            {first.label} · {Math.round((first.value / whole) * 100)}%
          </span>
        </div>
      );
    }
    if (type === "kpi" || type === "custom_kpi") {
      const first = pairs[0]!;
      return (
        <div className="flex w-full flex-col gap-[2px]">
          <span className="num tabular text-[17px] leading-none text-text-primary">
            {formatEur(first.value, "sum")}
          </span>
          {first.label ? (
            <span className="truncate text-[10.5px] text-text-muted">{first.label}</span>
          ) : null}
        </div>
      );
    }
    /* A LEDGER NEEDS TWO DIFFERENT NAMES. Measured on the running shelf: one row drew
       `2026-08  € 100,00` above `2026-08  € 200,00` — the same label twice, because the block it
       portrays is grouped by month and the tile shows the first two rows of it. Two identical names
       with two different amounts is the one thing a ledger must never print, and on a shelf it also
       fails the job of the tile, which is to make five reports look like five reports. Bars carry
       the same two figures and claim nothing about their names. */
    const named = pairs.slice(0, 2);
    const distinct =
      named.every((pair) => pair.label.trim() !== "") && named[0]?.label !== named[1]?.label;
    return distinct ? ledger(named) : <MiniBars bars={pairs} />;
  })();

  return (
    <div
      data-template-preview={previewId}
      data-template-portrait={widget.type}
      aria-hidden
      className="mb-2 flex items-center overflow-hidden rounded-input border border-border-soft bg-bg-tint px-2.5"
      style={{ height: TILE_H }}
    >
      {body}
    </div>
  );
}
