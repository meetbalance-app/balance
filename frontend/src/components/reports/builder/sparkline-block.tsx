"use client";

/**
 * Her sparkline on the sheet — `BOUWERSCHERM.md` §30 and `tekeningen/Balance - sparkline.dc.html`
 * (12 September 2026), drawn from the same rows the canvas and the PDF are handed.
 *
 * WHAT IT IS, in her sentence: "een kwart, één reeks, geen as — en omdat hij geen as heeft, draagt
 * hij zijn as in twee regels woorden". The shell above this component draws the title and the
 * hairline; this draws what her drawing puts under them, in her order and her sizes:
 *
 *   the amount of now      Newsreader 23px, line 1.1 — "op 23, niet op 30: hier is de lijn het
 *                          onderwerp en het getal het eindpunt ervan"
 *   the line               30px tall, stroke 1.6px with `vector-effect: non-scaling-stroke`, in
 *                          the warm graphite that has no direction (`--c-transfer`, the ink her
 *                          tokens give a movement that is neither income nor expense) — "inkt,
 *                          geen signaal"
 *   the zero hairline      only when the series crosses zero, one step darker than the block
 *                          hairline so it survives the press (P3)
 *   the last point's dot   4.5px, always, only the last — "twaalf stippen maken een lijn tot een
 *                          tabel"
 *   two lines of 10.5      the range in time and the range in money, muted, tabular
 *
 * WHAT IT DELIBERATELY DOES NOT DRAW is listed on her drawing under "Wat er bewust niet in staat":
 * no value axis, no legend, no comparison, no marked points but the last, no fill under the line
 * (that is the area block), no colour that is a signal.
 *
 * EMPTY keeps the range in time and drops the amount and the line: "een lijn door niets is een
 * lijn die iets beweert. Het bereik in tijd blijft, want dat is wat er bekeken is."
 */

import { useT } from "@/lib/i18n/context";
import { formatEur } from "@/lib/utils";

import { blockEmptySentence, type BlockEmptyReason } from "./report-block-notice";
import {
  SPARKLINE_BOX,
  shortPeriodRange,
  sparklinePolyline,
  sparklineSeries,
  sparklineY,
} from "./sparkline-series";

export function SparklineBlock({
  rows,
  dimensionKey,
  metricKey,
  emptyReason,
  window,
}: {
  rows: ReadonlyArray<Record<string, unknown>>;
  /** `month` or `week` — the one dimension a sparkline carries. */
  dimensionKey: string;
  /** The one metric. */
  metricKey: string;
  /** Why the block drew nothing, when it drew nothing — the planner's word, never a guess here. */
  emptyReason?: BlockEmptyReason | null;
  /** The window the block was READ over, off the planner's stamp: the empty state prints it,
   *  because a range with no rows in it is still what was looked at. */
  window?: { fromDate: string; toDate: string } | null;
}) {
  const t = useT();
  const series = sparklineSeries(rows, dimensionKey, metricKey);
  const box = SPARKLINE_BOX;

  if (series.points.length === 0) {
    const range = window ? shortPeriodRange(window.fromDate, window.toDate) : null;
    return (
      <div data-sparkline="empty" className="report-block-shell flex h-full flex-col px-1 py-3">
        <div className="flex h-14 items-center text-[10.5px] text-text-muted">
          {blockEmptySentence(emptyReason ?? "no_rows", t)}
        </div>
        {range ? (
          <p
            data-sparkline-range
            className="mt-2 text-[10.5px] leading-[1.5] tabular-nums text-text-muted"
          >
            {range}
          </p>
        ) : null}
      </div>
    );
  }

  const first = series.points[0]!;
  const last = series.last!;
  const lastY = sparklineY(last.value, series.min, series.max, box);
  const zeroY = series.crossesZero ? sparklineY(0, series.min, series.max, box) : null;

  return (
    <div data-sparkline="drawn" className="report-block-shell flex h-full flex-col px-1 py-3">
      <p
        data-sparkline-now
        className="num font-serif text-[23px] leading-[1.1] tabular-nums text-text-primary"
      >
        {formatEur(last.value, "exact")}
      </p>
      <div className="relative mt-[7px]">
        <svg
          viewBox={`0 0 ${box.width} ${box.height}`}
          preserveAspectRatio="none"
          aria-hidden
          className="block w-full overflow-visible"
          style={{ height: box.height }}
        >
          {zeroY !== null ? (
            <line
              data-sparkline-zero
              x1={0}
              y1={zeroY}
              x2={box.width}
              y2={zeroY}
              stroke="rgb(var(--c-border-strong))"
              strokeWidth={1}
              vectorEffect="non-scaling-stroke"
            />
          ) : null}
          <polyline
            data-sparkline-line
            points={sparklinePolyline(series, box)}
            fill="none"
            stroke="rgb(var(--c-transfer))"
            strokeWidth={1.6}
            strokeLinejoin="round"
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        <span
          data-sparkline-dot
          aria-hidden
          className="absolute h-[4.5px] w-[4.5px] rounded-full bg-text-primary"
          style={{ right: -2, top: lastY - 2.25 }}
        />
      </div>
      {/* SANS, NOT THE SERIF (R21): a 10.5px amount is Instrument, so no `num` here — only the
          digit-width guarantee. Her paperMeta is the body face too. */}
      <p
        data-sparkline-range
        className="mt-2 text-[10.5px] leading-[1.5] tabular-nums text-text-muted"
      >
        {shortPeriodRange(first.key, last.key)}
        <br />
        {formatEur(series.min, "exact")}
        {series.min !== series.max ? ` – ${formatEur(series.max, "exact")}` : ""}
      </p>
    </div>
  );
}
