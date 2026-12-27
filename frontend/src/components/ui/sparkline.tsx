"use client";

import { useId } from "react";
import { cn } from "@/lib/utils";
import { measuredExtent, withMeasuredGaps } from "@/lib/utils";

/** One observation: the day it was measured, and what it was. */
interface SparkPoint {
  date: string;
  value: number;
}

interface SparklineProps {
  /**
   * Series to plot, DATED. Needs at least 2 measured points to render anything.
   *
   * IT TAKES DATES RATHER THAN BARE NUMBERS, and that is the whole of #429. Index-spaced, a day
   * with no snapshot simply was not in the array, so the line joined the days either side of it
   * and drew a slope nobody measured — over a gap the line's one justification, that every
   * intermediate day was observed, is exactly as untrue as it would be for a manual account's
   * flat stretch, which is the line the designer refused. Her ruling for this one: place it on
   * time and let it BREAK over a gap. No dotted stroke — dotted already means future.
   */
  points: readonly SparkPoint[];
  /** Intrinsic viewBox size; the SVG stretches horizontally to its container. */
  width?: number;
  height?: number;
  strokeWidth?: number;
  /** Render a soft area fill below the line. */
  fill?: boolean;
  /**
   * Draw a hairline at zero when the series crosses it.
   *
   * A sparkline is scaled to its own min and max, so a balance that dips to −€ 3 puts that dip at
   * the bottom of the box and NOTHING says the shape went through zero — the caption then reads
   * "laagste −€ 3" beside a line that appears to stay positive, and the two numbers meant to make
   * the line readable end up contradicting it. The rule is drawn only when it is true: no
   * crossing, no line.
   */
  zeroLine?: boolean;
  /** Stroke/fill follow `currentColor`, so set the color via a text-* class. */
  className?: string;
}

/**
 * Lightweight trend line — pure SVG, no chart library. Decorative by design
 * (the underlying value is always shown as text elsewhere), so it is hidden
 * from assistive tech.
 */
export function Sparkline({
  points,
  width = 120,
  height = 32,
  strokeWidth = 1.75,
  fill = true,
  zeroLine = false,
  className,
}: SparklineProps) {
  const gradientId = useId();

  /* A HOLE GETS ITS REAL SIZE, measured or not — the same helper the net-worth trend uses one
     card over, so the days either side of a gap are as far apart on screen as they are in time.

     NOT the day grid this used to fill. A balance snapshot is written when a sync RUNS, so an
     account is only daily if the box was on every day. Counted on the review instance: one
     account of seven keeps a four-day cadence, and against a one-day grid five of its eleven
     readings fell into runs of one — and a run of one draws nothing (see `drawable` below). Half
     that card's history was missing. The other sixteen accounts here are daily and are unchanged,
     which is the point of reading the cadence instead of assuming it. */
  const spanned = withMeasuredGaps(points.map((p) => ({ date: p.date, value: p.value })));
  const measured = spanned.filter((p): p is (typeof spanned)[number] & { value: number } =>
    Number.isFinite(p.value),
  );
  if (measured.length < 2) return null;

  /* Through `measuredExtent`, not `Math.min(...)`: a series holding a gap coerces to 0 there and
     drags the floor of the box to zero, flattening every real point against it. */
  const extent = measuredExtent(measured.map((p) => p.value));
  if (!extent) return null;
  const { min, max } = extent;
  const span = max - min || 1;
  const pad = strokeWidth;
  const innerH = height - pad * 2;

  const t0 = spanned[0]!.ts;
  const tSpan = spanned[spanned.length - 1]!.ts - t0 || 1;
  const xOf = (ts: number) => ((ts - t0) / tSpan) * width;
  const yOf = (v: number) => pad + (1 - (v - min) / span) * innerH;

  /* One run of consecutive measured days per segment. A day with no value ends the run, which is
     what makes the line break instead of bridging. A single measured day between two gaps is its
     own run of one and draws nothing — a point with no neighbour has no slope to state. */
  const segments: { x: number; y: number }[][] = [];
  let run: { x: number; y: number }[] = [];
  for (const point of spanned) {
    if (Number.isFinite(point.value)) {
      run.push({ x: xOf(point.ts), y: yOf(point.value as number) });
    } else if (run.length) {
      segments.push(run);
      run = [];
    }
  }
  if (run.length) segments.push(run);

  const drawable = segments.filter((seg) => seg.length >= 2);
  const path = (seg: { x: number; y: number }[]) =>
    seg.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(" ");

  const zeroY = min < 0 && max > 0 ? pad + (1 - (0 - min) / span) * innerH : null;

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      width="100%"
      height={height}
      preserveAspectRatio="none"
      className={cn("overflow-visible", className)}
      aria-hidden="true"
    >
      {fill && (
        <>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="currentColor" stopOpacity={0.18} />
              <stop offset="100%" stopColor="currentColor" stopOpacity={0} />
            </linearGradient>
          </defs>
          {/* PER SEGMENT, not one shape under the whole box: a single area path closed at the far
              corners would fill straight across a gap and put colour under days that have no
              value, which is the same false statement as the line making the same journey. */}
          {drawable.map((seg, i) => (
            <path
              key={`area-${i}`}
              d={`${path(seg)} L${seg[seg.length - 1]!.x.toFixed(2)},${height} L${seg[0]!.x.toFixed(2)},${height} Z`}
              fill={`url(#${gradientId})`}
              stroke="none"
            />
          ))}
        </>
      )}
      {zeroLine && zeroY !== null && (
        <line
          x1={0}
          x2={width}
          y1={zeroY}
          y2={zeroY}
          stroke="currentColor"
          strokeWidth={1}
          strokeDasharray="2 3"
          strokeOpacity={0.45}
          vectorEffect="non-scaling-stroke"
        />
      )}
      {drawable.map((seg, i) => (
        <path
          key={`line-${i}`}
          d={path(seg)}
          fill="none"
          stroke="currentColor"
          strokeWidth={strokeWidth}
          strokeLinejoin="round"
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </svg>
  );
}
