"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AreaChart,
  Area,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  ReferenceLine,
} from "recharts";
import { RefreshCw } from "lucide-react";
import {
  useCashflow,
  useMilestones,
  useNetWorthEntries,
  useNetWorthHistory,
  useTriggerSync,
} from "@/hooks/use-api";
import { useInViewOnce } from "@/hooks/use-in-view";
import {
  cn,
  formatDate,
  formatEur,
  lastWholeMonths,
  monthLabel,
  parseIsoDate,
  withMeasuredGaps,
} from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { useChartColors } from "@/hooks/use-chart-colors";
import { ErrorState } from "./error-state";
import { CardEmpty, CardSkeleton, CardStale } from "./card-states";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { stroke16 } from "@/lib/icon-stroke";
import { CardDetail } from "@/components/ui/card-detail";
import { MilestonesDialog } from "@/components/dashboard/milestones-dialog";
import { netWorthSpan } from "./net-worth-breakdown";
import { useRestMode } from "@/hooks/use-rest-mode";

type TooltipProps = {
  active?: boolean;
  payload?: Array<{ value: number; dataKey?: string; name?: string }>;
  label?: string;
};

function ChartTooltip({ active, payload, label }: TooltipProps) {
  if (!active || !payload?.length) return null;
  const primary = payload.find((entry) => entry.dataKey === "primaryValue")?.value;
  const value = primary ?? payload[0]?.value ?? 0;
  return (
    <div className="bg-bg-surface border border-border rounded-xl shadow-lg px-3 py-2 text-xs min-w-[120px]">
      {label && <p className="font-semibold text-text-primary mb-1">{label}</p>}
      {/* One month reads like one measurement, but net worth is every account rolled up —
        so whole units, here and on the headline. */}
      <p className="tabular-nums font-bold text-text-primary font-amount">
        {formatEur(value, "sum")}
      </p>
    </div>
  );
}

/**
 * The twelve-month development — Vermogen's DRAWER, and nothing else.
 *
 * Her design makes this the KPI card's drawer rather than a card of its own ("lade |
 * Vermogensontwikkeling: twaalfmaandslijn"), and that is the only way it is rendered: one call
 * site, `kpi-hero.tsx`, inside that drawer. The phone has its own component.
 *
 * IT USED TO CARRY A `bare` PROP with a card shape behind it, and the prop was passed on every
 * call. Seventeen conditions in this file hung on a switch with one setting — including a head
 * and a 30px answer block that were permanently hidden. That is worse than dead: a reader
 * opening this file saw how this card states its answer, and it does not; the card above it
 * does. A variant that can only take one shape is an assumption with a switch drawn round it.
 */
export function NetWorthTrend() {
  const t = useT();
  const { C } = useChartColors();
  const { ref: chartRef, inView } = useInViewOnce<HTMLDivElement>();
  const [milestonesOpen, setMilestonesOpen] = useState(false);

  /* TWELVE WHOLE MONTHS — her ruling of 13 August, and this card is what produced it. "The same
     day last year" is eleven whole months and two halves: not thirteen and not twelve, a span
     that cannot be said in months at all, under a label that says it in months. With four months
     of history the label read "4 MAANDEN" and was true; with a full year it would have read
     "13 MAANDEN" over a line her design calls twelve. Now it can only be twelve. */
  const from = useMemo(() => lastWholeMonths(12), []);

  const { data, isLoading, isFetching, isError, refetch, dataUpdatedAt } = useNetWorthHistory({
    from_date: from,
  });
  /* HER DECOMPOSITION, and it needs no new endpoint. Her drawer splits the twelve-month change
     into what you PUT IN and what the market did with it:

       Gegroeid          +€ 5.547     the change in net worth over the window
       ↳ Zelf ingelegd    € 6.240     what you kept out of your own flows
       ± Waarde bezittingen −€ 678     the remainder — revaluation

     `grown = paid-in + revaluation` is an identity, so two of the three are enough. The change
     comes from the history series we already draw; the paid-in half is the sum of net cashflow
     over the same months, which `/dashboard/cashflow` already returns per month.

     WHAT THE REMAINDER REALLY HOLDS, stated because a label that overclaims is worse than none:
     anything that moves net worth WITHOUT passing through cashflow lands here. Revaluation is
     most of it, but a category excluded from cashflow also lands here — her own excluded-
     categories drawer says so in as many words ("niet meegeteld in inkomen, kosten en cashflow —
     wel in je vermogen"), and so does a manual balance correction. */
  const { data: flow } = useCashflow({ from_date: from });
  /* WHOSE MONEY IS BEING COMPARED. The split above is only a split while both terms answer for
     the same set of accounts over the same span; this says when they stopped. */
  const { data: entries } = useNetWorthEntries({ from_date: from });
  const { data: milestones } = useMilestones();
  const triggerSync = useTriggerSync();

  /* THE MEASURED DAYS, and separately the series the chart draws. The two differ by the holes:
     `withMeasuredGaps` puts one valueless entry inside each one, which breaks the line across it
     while the time axis gives it its real width. Everything that READS the series — the span, the
     two ends, the growth — uses `measured`, because a day with no value is not a point to reason
     about. */
  const measured = useMemo(
    () =>
      (data ?? []).map((p) => ({
        date: p.date,
        label: monthLabel(p.date),
        primaryValue: p.balance,
        computed: p.computed === true,
      })),
    [data],
  );
  /* NOT `withTimeGaps(measured, "day")`, which is what stood here and drew nothing on a history
     that is not daily. A snapshot is written when a sync runs; on a monthly one the day grid put
     346 valueless rows between 19 points, so every point was isolated and recharts closed each
     one with a bare `Z`. Measured on the review instance: twelve lone points and a single 3.6px
     curve at x 295 of 305 — a year of history as a stub against the right edge. */
  const chartData = useMemo(
    () =>
      withMeasuredGaps(measured).map((row, i, rows) => ({
        ...row,
        /* THE CALCULATED STRETCH IS DOTTED (#1559, her answer 1b of 26 September 2026): the line
           is two series over the one the fill keeps. A step that starts at a calculated point is
           dotted, so the first measured point is in both and the two meet on it; from there the
           line is solid. A hole carries no value and breaks both, as it breaks the fill. */
        calculatedLine: row.computed || rows[i - 1]?.computed ? row.primaryValue : undefined,
        measuredLine: row.computed ? undefined : row.primaryValue,
      })),
    [measured],
  );

  // ONE point is already an answer — the card states today's balance from it — so the gate counts
  // that as data. Two is what the LINE needs, and that stays `hasData` below.
  const hasPoints = measured.length > 0;
  /* `isFetching`, NOT `isLoading`. TanStack holds `isLoading` true only while there is nothing
     yet, so `dimmed` — which is `loading AND has figures` — was a term that could never be true
     on this card: the refresh state her table describes ("bij een VERVERS blijven de oude
     cijfers op 60% opacity") was written here, wired here, and unreachable here. A refresh
     redrew the card at full strength with no sign that anything was happening. */
  const { skeleton, dimmed } = useSkeletonGate(isFetching, hasPoints);
  const { errored, showStale } = useStaleFallback(isError, hasPoints);

  // Map each milestone to the closest chart data point label
  const milestoneMarkers = useMemo(() => {
    if (!milestones || !measured.length) return [];
    // Non-null: the `!chartData.length` guard above returns early, so index 0
    // and index length-1 are guaranteed to reference existing elements.
    const first = measured[0]!.date;
    const last = measured[measured.length - 1]!.date;
    return milestones
      .filter((m) => m.date >= first && m.date <= last)
      .map((m) => {
        const closest = measured.reduce((a, b) =>
          Math.abs(new Date(a.date).getTime() - new Date(m.date).getTime()) <
          Math.abs(new Date(b.date).getTime() - new Date(m.date).getTime())
            ? a
            : b,
        );
        // The pin's x is now a timestamp, like the axis: a label was a category value and
        // the axis no longer speaks that.
        return { xLabel: parseIsoDate(closest.date).getTime(), milestone: m };
      });
  }, [milestones, measured]);

  const { rest } = useRestMode();

  // R17: the flag button is detail, and a hidden control may not leave its state behind — the
  // milestones panel would sit open under a chart with nothing left on the card to close it.
  // Reset, not hide.
  useEffect(() => {
    if (rest) setMilestonesOpen(false);
  }, [rest]);

  /* The two ends of the window, and the split. `points` is the series the chart draws, so the
     endpoints are the ones a reader sees at the left and the right of the line.

     THE ARITHMETIC LIVES IN `net-worth-breakdown.ts` and not here, beside the other four derived
     figures this card states. It was inline while it had one condition; it now has four, two of
     them about whether the two terms are comparable at all, and a decision of that size taken
     inside a render is a decision with no test on it. */
  const span = useMemo(
    () => netWorthSpan(measured, flow, entries, from),
    [measured, flow, entries, from],
  );

  /* HER LINE, measured in her own drawer: stroke `rgb(110, 99, 85)` at 1.5 and the same colour
     underneath at 10%. That is --h5, which `colors.ts` calls `muted` — not the near-black accent
     (36, 30, 22) this drew, which is why our line read as ink where hers reads as a trace. The
     accent branch was the card shape's, and there is no card shape. */
  const chartColor = C.muted;
  const hasData = measured.length >= 2;

  return (
    <div
      // Her card stacks head, answer and chart on one gap — --cg, 17px. Ours put a margin over
      // the answer and nothing over the chart, so the trend started on top of the reading line.
      className="flex flex-col gap-[17px]"
    >
      {/* The body, in four states. There is no head: the drawer hangs under Vermogen's own, and
        a second title two centimetres below the first names the same thing twice. */}
      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {errored ? (
        /* ── Error ── warn, not danger, and only with no series to show: `dataUpdatedAt` says when
          the card last had an answer. */
        <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
      ) : skeleton ? (
        /* ── Loading ── the answer bar and its reading line, then two rows for the chart's own
          measure. It replaced a 28px bar and an 88px plate — a grey copy of the layout rather than
          bars on the figures that are coming. */
        <CardSkeleton />
      ) : hasPoints ? (
        /* One flex item carries the refresh dim and repeats the card's 17px gap, so the answer and
          the chart stay exactly where they were. */
        <div
          className={cn(
            /* HER DRAWER, measured off her own markup: a flex row at `align-items:stretch` with
              `gap:24px`, the line column at `flex:1.15` and the split at `flex:1`, a 1px rule
              between them. */
            "flex flex-col gap-[17px] sm:flex-row sm:items-stretch sm:gap-[24px]",
            dimmed && "opacity-60 transition-opacity duration-[var(--t-vinger)]",
          )}
        >
          {/* THE ANSWER IS NOT REPEATED HERE, and it never was: this block carried `hidden` on
            the only shape this component renders in, so the 30px figure, the R18 anchor and the
            scrubber that fed them were markup nobody could reach. Her own rule for the Welzijn
            drawer says the same thing — a drawer that opens under an answer and starts by
            restating it has spent its first line saying nothing — and Vermogen states the figure
            two centimetres above. Her twelve-month drawer opens on the line itself.

            The scrubber went with it. `useChartScrubber` set an index that only the hidden
            figure and the hidden anchor ever read, so scrubbing the line changed nothing on
            screen; the chart's own tooltip is what names a month, and it stays. */}
          {/* HER LEFT COLUMN: `flex:1.15`, `gap:6px` — the span label, the line, and the two
            ends under it. `contents` in the card's own state, so the wrapper vanishes from the
            layout there and the chart keeps the place it has always had. */}
          <div className={cn(span ? "flex min-w-0 flex-col gap-[6px] sm:flex-[1.15]" : "contents")}>
            {/* HER MICRO-LABEL over the line — hers reads "TWAALF MAANDEN". Ours names the span the
            line ACTUALLY covers: the window is twelve months, but a fresh install has snapshots
            for four of them, and a label claiming twelve over a line that draws four is the kind
            of figure this whole round is about. It says "TWAALF MAANDEN" by itself once there are
            twelve. */}
            {span && (
              /* THE SPLIT IS BACK, ON THE ROW THAT WAS ALREADY THERE. It used to be three stacked
                 rows, a reading sentence and a withheld-reason sentence — five lines of drawer
                 above a chart, which is what the maintainer cleared. He asked for the answer back
                 in a shape that costs no more room than the drawer now has, and this row was 90%
                 empty: a micro-label on the left and nothing to its right.
                 So it is one line, right-aligned, on the smallest rung. `grown = paid-in +
                 revalued` is an identity, so nothing here is derived twice; and when the split is
                 withheld the same line says WHY instead of leaving a gap, which is the half that
                 made three dashes read as breakage. */
              <div className="flex items-baseline justify-between gap-3">
                <p className="label-group flex-none">
                  {t("netWorthTrend.spanMonths", { count: span.months })}
                </p>
                {span.revalued !== null ? (
                  <p className="tabular min-w-0 truncate text-[9px] leading-[1.4] text-text-muted">
                    {t("netWorthTrend.splitInline", {
                      grown: formatEur(span.grown, "row", undefined, true),
                      paidIn: formatEur(span.paidIn, "row"),
                      revalued: formatEur(span.revalued, "row", undefined, true),
                    })}
                  </p>
                ) : (
                  (span.entry || !span.coversWindow) && (
                    <p className="min-w-0 truncate text-[9px] leading-[1.4] text-text-muted">
                      {span.entry
                        ? t("netWorthTrend.splitAfterEntry", {
                            date: formatDate(span.entry.date),
                          })
                        : t("netWorthTrend.splitShortRecord", {
                            date: formatDate(span.first.date),
                          })}
                    </p>
                  )
                )}
              </div>
            )}

            {/* Chart — one snapshot is a figure but not yet a line, so the shape's slot says when the
            line arrives instead of drawing an 88px box round a single point. No action on this
            one: a snapshot is taken per DAY, so today's sync cannot add the second one. */}
            {!hasData ? (
              /* HER RULE: a waiting card COUNTS DOWN. One snapshot is not "no data" — it is one of
              the two the line needs, and saying so turns an indefinite wait into a known one.
              The threshold in the sentence is OUR two, not her three: `hasData` above draws the
              line from the second snapshot, and a sentence promising a third would be waiting
              for something that already happened. */
              <CardEmpty section>{t("netWorthTrend.emptyLine")}</CardEmpty>
            ) : (
              <div
                role="img"
                aria-label={t("chart.ariaLabel.netWorth")}
                ref={chartRef}
                style={{ minHeight: 52 }}
              >
                {inView && (
                  <ResponsiveContainer width="100%" height={52}>
                    <AreaChart data={chartData} margin={{ top: 4, right: 0, left: 0, bottom: 0 }}>
                      {/* A TIME AXIS, not a category one. Keyed on the label, points were
                        spaced by array index and a five-day hole took zero width — so every
                        distance between two readings was drawn equal, on a line where the time
                        between two points is half of what it says. */}
                      <XAxis
                        dataKey="ts"
                        type="number"
                        scale="time"
                        domain={["dataMin", "dataMax"]}
                        hide
                      />
                      <YAxis hide domain={["auto", "auto"]} />
                      {/* R17: the pins STAY. They are marks ON the shape, not a block beside it — the
                  line is the one shape this card keeps, and a pin is part of what it says. What
                  goes is the panel that manages them. */}
                      {milestoneMarkers.map(({ xLabel, milestone }) => (
                        <ReferenceLine
                          key={milestone.id}
                          x={xLabel}
                          stroke={C.accent}
                          strokeDasharray="4 3"
                          strokeWidth={1.5}
                          label={{ value: milestone.icon ?? "📌", position: "top", fontSize: 10 }}
                        />
                      ))}
                      <Tooltip content={<ChartTooltip />} />
                      {/* Her trend: a 1.5 line in the accent and one flat wash under it at 8%. Ours
                  drew a 2.2 line at 92% opacity over a gradient fading 20% to nothing — heavier
                  on top and heavier underneath, which is why the card read as a chart with a
                  figure above it rather than a figure with its history behind it. */}
                      <Area
                        dataKey="primaryValue"
                        stroke="none"
                        fill={chartColor}
                        fillOpacity={0.1}
                        type="monotone"
                        dot={false}
                        activeDot={{ r: 4, strokeWidth: 0, fill: chartColor }}
                      />
                      {/* The line over the fill, in two halves (her 1b): dotted where calculated,
                        solid from the first measured point, in one colour and one width. */}
                      <Line
                        dataKey="calculatedLine"
                        stroke={chartColor}
                        strokeWidth={1.5}
                        strokeDasharray="2 3"
                        dot={false}
                        activeDot={false}
                        type="monotone"
                      />
                      <Line
                        dataKey="measuredLine"
                        stroke={chartColor}
                        strokeWidth={1.5}
                        dot={false}
                        activeDot={false}
                        type="monotone"
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                )}
              </div>
            )}

            {/* THE TWO ENDS OF THE LINE, named. Her drawer writes them under the chart — "aug 2025 ·
            € 18,9K" and "jul 2026 · € 24,4K" — and without them the line is a shape with no
            scale: you can see that it rose without being able to say from what to what. */}
            {span && (
              <div className="flex items-baseline justify-between gap-3 text-[10.5px] leading-none text-text-muted">
                <span>
                  {monthLabel(span.first.date)} {span.first.date.slice(0, 4)} ·{" "}
                  {/* R21 — at 10.5px a figure is SANS, never the serif. These two are captions on
                  the line, not answers. */}
                  <span className="tabular">{formatEur(span.first.primaryValue, "row")}</span>
                </span>
                <span>
                  {monthLabel(span.last.date)} {span.last.date.slice(0, 4)} ·{" "}
                  <span className="tabular">{formatEur(span.last.primaryValue, "row")}</span>
                </span>
              </div>
            )}
          </div>

          {/* The rule between her two columns: a 1px element with a vertical inset, the same shape
            the card above it uses, and it exists only where there are two columns to divide. */}
          {span && <span className="hidden w-px flex-none bg-border-soft sm:block" aria-hidden />}

          {/* HER DRAWER SAYS WHAT YOU CAN DO ABOUT IT, ours said what there is.

            This is the rule the owner drew out of the whole set, and this card is where it shows
            most: her drawer separates the money you PUT IN from what the market did with it, and
            closes on the sentence that names which of the two moved. Ours repeated the answer
            already standing above it and added a twelve-month total — two figures, no reading.

            The split is an identity (grown = paid-in + revalued), so nothing is invented; the
            paid-in half is the sum of net cashflow over the same twelve months. Only in the
            drawer: on the card the answer above it is the point, and this would be a second one. */}
          {/* THE DRAWER IS THE CHART, and nothing else — the maintainer's C, 6 September 2026.
            It held a three-way split, a sentence reading which way it went, a sentence saying why
            that split was unavailable, a known-limitation clause and a milestone list, all above
            the graph. The figure explains itself where it stands now, so every one of those was a
            second or third telling.
            The reason-sentence went with the split rather than after it: it existed to explain a
            missing row, and with no row there is nothing missing to explain. Where a figure IS
            withheld the explanation now sits in the figure's own panel, which is where somebody
            asking about the number already is. The known limitation moved there too — it is
            carried by no other surface, so dropping it would have removed the warning outright. */}
        </div>
      ) : isLoading ? null : (
        /* ── Empty ── no snapshot has ever been written, which is the one case a sync can hurry:
          each sync records the day's snapshot, and the line needs two of them. One line, one
          action, no illustration. */
        <CardEmpty
          action={
            <button
              type="button"
              onClick={() => triggerSync.mutate()}
              disabled={triggerSync.isPending}
              className="inline-flex items-center gap-1.5 rounded-[9px] border border-[color:var(--ctl-line)] bg-ctl-bg px-[10px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover disabled:opacity-[var(--disabled-opacity)]"
            >
              <RefreshCw size={11} strokeWidth={stroke16(1.3)} aria-hidden />
              {t("netWorthTrend.emptyAction")}
            </button>
          }
        >
          {t("netWorthTrend.emptyMechanism")}
        </CardEmpty>
      )}

      {/* HER SPLIT: the drawer SHOWS, the work surface EDITS. Reading is detail on Vermogen's
        answer and may live in its drawer; adding and deleting is work and lives in a dialog on
        the shell, where growing is allowed. What stood here was a list truncated at 128px — and
        the truncation was there because a card may not grow, which is what produced the scroll
        area in the first place. Two rules pointing one way.

        FIVE ROWS, then a button, which is her rule for a long list in a card. Newest first,
        never "the first five from the database". */}
      {/* THE CAVEAT AND THE MILESTONE LIST ARE OUT — the maintainer's C. The caveat is not gone
        from the product: `KNOWN_LIMITS` still carries it and it still reaches the reader on the
        account card, which is where a loan actually is. Repeating it under a chart that no longer
        shows the split it was about was the third telling.
        The "Manage milestones" link below stays, so the feature keeps its way in — the markers on
        the chart are the milestones a reader sees, and the list under it was the same information
        a second time. */}
      <CardDetail>
        <button
          type="button"
          onClick={() => setMilestonesOpen(true)}
          className="text-[11.5px] text-text-muted underline decoration-border-strong underline-offset-[3px] transition-colors hover:text-text-primary"
        >
          {t("netWorthTrend.manageMilestones")}
        </button>
      </CardDetail>
      {milestonesOpen && <MilestonesDialog onClose={() => setMilestonesOpen(false)} />}
    </div>
  );
}
