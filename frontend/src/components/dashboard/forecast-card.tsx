"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Info, TrendingUp } from "lucide-react";
import { useForecast } from "@/hooks/use-api";
import { formatDate, formatEur, formatPercent, cn, measuredInk } from "@/lib/utils";
import { ExplainableUnit } from "./figure-explain";
import { useT } from "@/lib/i18n/context";
import { CardAnswer, CardTile } from "@/components/ui/card-header";
import { CardDetail } from "@/components/ui/card-detail";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { ErrorState } from "@/components/dashboard/error-state";
import { CardEmpty, CardSkeleton, CardStale } from "@/components/dashboard/card-states";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { BoardCardMenu } from "@/components/ui/card-menu";
import { stroke16 } from "@/lib/icon-stroke";

function confidenceFactorLabel(
  key: string,
  t: (key: string, vars?: Record<string, string | number>) => string,
  basedOnMonths: number,
  day: number,
  total: number,
): string {
  if (key === "history_coverage") {
    return t("forecast.basis", { count: basedOnMonths });
  }
  if (key === "month_progress") {
    return t("forecast.progress", { day, total });
  }
  if (key === "income_visibility") {
    return t("forecast.actualIncome");
  }
  if (key === "expense_stability") {
    return t("forecast.dailySpend");
  }
  return t("forecast.projected");
}

export function ForecastCard() {
  const t = useT();
  const { data, isLoading, isFetching, isError, refetch, dataUpdatedAt } = useForecast();
  // A forecast with no completed month behind it is not a figure — the endpoint answers, but
  // `based_on_months === 0` means there is nothing to average, so that response is EMPTY and not
  // data. The gate has to be told the same thing, or a card showing the empty line would count as
  // filled and dim on the next refresh.
  const hasData = Boolean(data && data.based_on_months > 0);
  /* `isFetching`, NOT `isLoading`. TanStack holds `isLoading` true only while there is nothing
     yet, so `dimmed` — which is `loading AND has figures` — was a term that could never be true
     on this card: the refresh state her table describes ("bij een VERVERS blijven de oude
     cijfers op 60% opacity") was written here, wired here, and unreachable here. A refresh
     redrew the card at full strength with no sign that anything was happening. */
  const { skeleton, dimmed } = useSkeletonGate(isFetching, hasData);
  const { errored, showStale } = useStaleFallback(isError, hasData);
  const [confidenceOpen, setConfidenceOpen] = useState(false);
  const closeConfidenceHoverTimeoutRef = useRef<number | null>(null);

  function openConfidencePopover() {
    if (closeConfidenceHoverTimeoutRef.current !== null) {
      window.clearTimeout(closeConfidenceHoverTimeoutRef.current);
      closeConfidenceHoverTimeoutRef.current = null;
    }
    setConfidenceOpen(true);
  }

  /**
   * 120ms, not 0 — and the zero was a race, not a delay.
   *
   * The panel opens 8px under the word, so a reader crossing into it leaves the trigger for a
   * frame or two first. At 0ms whether the panel survives that gap depends on whether the
   * browser delivers the panel's `mouseenter` before the timeout fires, which is exactly the
   * flicker the owner saw: the thing opens, shuts, opens. A delay long enough to cross 8px and
   * short enough not to feel sticky settles it, and the panel's own `mouseenter` still cancels
   * it the moment the pointer lands.
   */
  function closeConfidencePopoverSoon() {
    if (closeConfidenceHoverTimeoutRef.current !== null) {
      window.clearTimeout(closeConfidenceHoverTimeoutRef.current);
    }
    closeConfidenceHoverTimeoutRef.current = window.setTimeout(() => {
      setConfidenceOpen(false);
      closeConfidenceHoverTimeoutRef.current = null;
    }, 120);
  }

  useEffect(() => {
    return () => {
      if (closeConfidenceHoverTimeoutRef.current !== null) {
        window.clearTimeout(closeConfidenceHoverTimeoutRef.current);
      }
    };
  }, []);

  /* THROUGH THE PROJECT FORMATTER. A bare `Intl` with `month: "short"` returns a NUMBER in five
     of the twenty-two locales, and R13 rules out a numeric month outright — `formatDate` carries
     the guard that catches exactly that, plus the local-midnight parse this hand-rolled `new
     Date()` gets wrong for a UTC-negative offset. */
  const endDateLabel = data
    ? formatDate(`${data.month}-${String(data.days_total).padStart(2, "0")}`)
    : "";
  /* The other end of the axis, in the SAME form. Hers reads "1 jul · vandaag · 31 jul"; ours read
     "1 aug · vandaag · 31 augustus" — one end abbreviated and the other spelled out, which makes
     the two ends of one axis look like two different kinds of label. */
  const monthStartLabel = data ? formatDate(`${data.month}-01`) : "";

  /* WHAT THIS CARD ANSWERS, and it changed on the owner's ruling of 2026-08-04: the payment
     account at the end of the month, not net worth. Her two reasons — net worth already has its
     own card, so forecasting it leaves two cards answering the same quantity where one is the
     other plus time; and "do I make it to the end of the month" is a board question you can act
     on today, where "where am I heading" is a report question.
     Falls back to net worth when the buffer could not be computed, because a card that answers
     the older question is better than a card with a hole in it. */
  const answersBalance = data?.projected_balance != null && data?.current_balance != null;
  /* `?? 0` ON THE FALLBACK LEG, and it was the half nobody looked at. The balance leg is
     null-guarded by `answersBalance`; the NET-WORTH leg it falls back to was not — so a net worth
     the server had refused arrived here as a plain zero and the card printed "€ 0" and "+€ 0"
     while the summary card beside it correctly showed a dash. `null` instead, and every figure
     derived from it follows: a sum with a hole is a hole. */
  const answerNow = answersBalance ? data!.current_balance! : (data?.current_net_worth ?? null);
  const answerEnd = answersBalance ? data!.projected_balance! : (data?.projected_net_worth ?? null);
  const projectedDelta = answerEnd == null || answerNow == null ? null : answerEnd - answerNow;
  /* The date the STARTING stand is true on. Shown always, not conditionally: a projection whose
     starting point is unstated cannot be checked, and unlike the net-worth delta there is no
     phrasing on this card that already implies it. Same key and same 11.5px muted line as
     Vermogen, so the two cards say it identically rather than inventing a second form. */
  const startAsOf = answersBalance ? null : (data?.current_net_worth_as_of ?? null);
  /* Read once here rather than twice below: the cone's width and the printed percentage are the
     same number, and two readings of it could drift apart. */
  /* NULL IS NOT ZERO (#763). Until two months have been observed the server states no confidence at
     all — one month has no spread — and `?? 0` read that as the lowest confidence there is: the
     widest cone and "0%". Unmeasured draws no cone and prints no percentage. */
  const confidence =
    data?.confidence_score != null && Number.isFinite(data.confidence_score)
      ? data.confidence_score
      : null;
  /* THROUGH THE FORMATTER, because the sentence no longer carries a literal "%": it did, and
     the same key elsewhere held a hand-rolled percentage, so the sign was written twice in some
     languages and once here. The formatter is the single place that decides the sign, the
     decimal mark and how many digits — hand-rounded to whole units this also printed "31" where
     the board writes "31%". */
  /* NO INCOME, NO RATE (#1719): the share saved has no denominator without an expected income, and
     "0%" read as "nothing saved". A dash, as every withheld figure on the board. */
  const savingsShare =
    data?.projected_income != null && data.projected_net != null && data.projected_income > 0
      ? (data.projected_net / data.projected_income) * 100
      : NaN;
  const savingsRate = Number.isFinite(savingsShare) ? formatPercent(savingsShare) : "—";
  /**
   * THE 66px LINE — the running balance through the month, solid where it happened and dashed
   * where it is still a projection.
   *
   * Built from `daily_actuals`, which the endpoint itself calls a "sparkline for elapsed days"
   * and which had no reader anywhere in the frontend. The past is the cumulative net day by day
   * from the month's opening balance; the future is one straight run from today to the projected
   * end, because that is all the projection claims — a curve there would draw detail the figure
   * does not have.
   */
  const { trend, trendPast, trendFuture, todayX, todayY, cone } = useMemo(() => {
    const days = data?.daily_actuals ?? [];
    // NO LINE WITHOUT ITS TWO ENDS. The whole shape — the opening balance, the scale, the cone —
    // is derived from `answerNow` and `answerEnd`, so a withheld figure has no curve to draw and
    // certainly not a flat one through zero. Same branch as "no data at all", because to a reader
    // the two are the same thing: there is nothing here that was measured.
    const nets = days.flatMap((d) => (d.net === null ? [] : [d.net]));
    if (
      !data ||
      days.length === 0 ||
      nets.length < days.length ||
      answerNow == null ||
      answerEnd == null
    ) {
      return {
        trend: [] as number[],
        trendPast: "",
        trendFuture: "",
        todayX: 0,
        todayY: 0,
        cone: "",
      };
    }
    const opening = answerNow - nets.reduce((sum, net) => sum + net, 0);
    let running = opening;
    const past = nets.map((net) => (running += net));
    const series = [...past, answerEnd];
    const lo = Math.min(...series);
    const hi = Math.max(...series);
    const span = hi - lo || 1;
    /**
     * THE CONE'S ROOM IS RESERVED BEFORE THE LINE IS PLACED, and getting that order wrong is
     * what made the first attempt clip. The projected end is nearly always the highest or the
     * lowest point in the window, so a scale that maps the series across the whole box puts it
     * flat against an edge — and then the band around it has nowhere to go. Measured that way:
     * the cone came out `M 150 64 L 300 2 L 300 27`, its top edge pinned to the ceiling.
     *
     * `up` and `down` are pixel amounts that depend on the confidence alone, never on the data,
     * so the band the line is drawn in can simply be narrowed by them first. The line gets
     * flatter as confidence falls, which is the honest cost of drawing the uncertainty at all.
     */
    const spread = confidence == null ? 0 : Math.max(0, Math.min(1, 1 - confidence));
    /* Her cone at her own 72%: 6 above the line and 18 below, on a 70-unit box. These are the
       two constants that reproduce that at 1 - 0.72 = 0.28. */
    const CONE_UP = 0.3;
    const CONE_DOWN = 0.92;
    let up = CONE_UP * spread * 70;
    let down = CONE_DOWN * spread * 70;
    /* A CEILING ON THE MOUTH, because those constants were fitted at 72% and nothing was holding
       them at 30%. At 48% — the confidence the review data actually produces — the cone wanted 44
       units of a 70-unit box, which stops being a band around a line and becomes a wedge with a
       line in it. 28 is just above her own 23.9, so her drawing is untouched at her value and
       only a genuinely uncertain month is reined in. Scaled together, so her asymmetry survives
       the cap. */
    const CONE_MAX = 28;
    if (up + down > CONE_MAX) {
      const k = CONE_MAX / (up + down);
      up *= k;
      down *= k;
    }
    // 6px of air top and bottom so the line never touches the box it lives in, and the cone's
    // own room inside that.
    const top = 6 + up;
    const bottom = 64 - down;
    const y = (v: number) => bottom - ((v - lo) / span) * (bottom - top);
    const lastPast = past.length - 1;
    /* THE AXIS IS THE MONTH, NOT THE LIST (#763). `x` spread the points evenly by their index, so
       three elapsed days and the projected end divided the width in four: the solid "what
       happened" part covered two thirds of an axis that names the whole month. Each point now
       stands on its own day — the past on its date, the end on the last day — so the solid part is
       exactly as long as the part of the month that has gone by. */
    const daysTotal = Math.max(2, data.days_total);
    const dayOf = (i: number) =>
      i < days.length ? Number(days[i]?.date.slice(8, 10)) || i + 1 : daysTotal;
    const x = (i: number) => ((dayOf(i) - 1) / (daysTotal - 1)) * 300;
    const path = (from: number, to: number) =>
      series
        .slice(from, to + 1)
        .map((v, k) => `${k === 0 ? "M" : "L"} ${x(from + k).toFixed(1)} ${y(v).toFixed(1)}`)
        .join(" ");
    /**
     * HER CONE — the band she draws around the dashed half, and the one shape of this card we
     * did not have.
     *
     * It starts at a POINT on today and widens to the end date, which is the statement: what has
     * happened is measured, what is ahead is not. Her own drawing is asymmetric — 6 above the
     * line and 18 below at the far edge — and that asymmetry is a claim worth keeping: a month
     * can turn out somewhat better than projected and a good deal worse, because the surprises
     * in a household month are nearly all costs.
     *
     * WHAT SETS THE WIDTH, and this is the part her static drawing cannot say: the confidence
     * score the card already prints. Her card shows 72%, so `CONE_UP` and `CONE_DOWN` above
     * reproduce her cone exactly at that value, and the cone collapses onto the line as
     * confidence approaches 1. Reported to her as the one thing invented here.
     *
     * IT IS NOT A PREDICTION INTERVAL and must never be read as one — the API returns no bounds,
     * only `confidence_score` with its own derivation trace. This is that score drawn, which is
     * why the accessible label says so in words rather than naming two amounts.
     */
    const endY = y(answerEnd);
    const coneTop = endY - up;
    const coneBottom = endY + down;
    const tx = x(lastPast);
    const ty = y(series[lastPast] ?? opening);
    return {
      trend: series,
      trendPast: path(0, lastPast),
      trendFuture: path(lastPast, series.length - 1),
      todayX: tx,
      todayY: ty,
      cone:
        spread > 0.01
          ? `M ${tx.toFixed(1)} ${ty.toFixed(1)} L 300 ${coneTop.toFixed(1)} L 300 ${coneBottom.toFixed(1)} Z`
          : "",
    };
  }, [data, answerNow, answerEnd, confidence]);

  const confidencePct = data && confidence != null ? Math.round(confidence * 100) : 0;
  const confidenceBarClass =
    data?.confidence_level === "high"
      ? "bg-income"
      : data?.confidence_level === "medium"
        ? "bg-accent"
        : "bg-expense";
  const confidenceFactors = data?.confidence_factors ?? [];
  // Her three bands, as BARS rather than a figure: >= 85% three, 60-84% two, below that one.
  const confidenceBars = confidencePct >= 85 ? 3 : confidencePct >= 60 ? 2 : 1;

  /** What the percentage rests on. Reachable from the word it explains, not from the head. */
  const confidenceDetail = data && (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2 text-[11.5px]">
        <span className="font-medium text-text-primary">{t("forecast.confidenceWord")}</span>
        <span className="tabular font-semibold text-text-secondary">{confidencePct}%</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-border">
        {/* NO GROW-FROM-ZERO. `beweging.md`: nothing moves when the page loads, and a bar
            filling from 0 to its value is the geometric twin of a counting figure — the same
            rule that forbids one ("een bedrag springt") forbids the other. It stands at its
            width, or the card is not there yet. */}
        <div
          className={cn("h-full rounded-full", confidenceBarClass)}
          style={{ width: `${confidencePct}%` }}
        />
      </div>
      <div className="space-y-1">
        {confidenceFactors.map((factor) => (
          <div key={factor.key} className="flex items-center justify-between gap-2 text-[11.5px]">
            <span className="truncate text-text-muted">
              {confidenceFactorLabel(
                factor.key,
                t,
                data.based_on_months,
                data.days_elapsed,
                data.days_total,
              )}
            </span>
            <span className="tabular font-medium text-text-secondary">
              {Math.round(factor.score * 100)}%
            </span>
          </div>
        ))}
      </div>
      <div className="space-y-1 border-t border-border pt-2 text-[11.5px]">
        <div className="flex items-center justify-between gap-2">
          <span className="text-text-muted">
            + {t("forecast.income")} ({t("forecast.remaining")})
          </span>
          <span
            className={cn(
              "tabular font-medium",
              measuredInk(data.expected_income_remaining, "text-income"),
            )}
          >
            {data.expected_income_remaining != null && "+"}
            {formatEur(data.expected_income_remaining, "row")}
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-text-muted">
            − {t("forecast.expenses")} ({t("forecast.remaining")})
          </span>
          <span
            className={cn(
              "tabular font-medium",
              measuredInk(data.expected_expenses_remaining, "text-expense"),
            )}
          >
            {data.expected_expenses_remaining != null && "−"}
            {formatEur(data.expected_expenses_remaining, "row")}
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-text-muted">
            {t("forecast.runwayDays", { days: data.remaining_days })}
          </span>
          <span className="tabular font-medium text-text-secondary">
            {Math.round(data.remaining_fraction * 100)}%
          </span>
        </div>
      </div>
    </div>
  );

  /* The three confidence bars, lifted out of the head so the cross-fade can place them.
     Same markup, same `aria-hidden`, same reason — see the note where they are used. */
  const confidenceMark =
    hasData && confidence != null ? (
      <span
        aria-hidden
        title={t("forecast.confidence", { pct: confidencePct })}
        className="flex flex-shrink-0 items-end gap-[2px] pt-[6px]"
      >
        {[0, 1, 2].map((i) => (
          <span
            key={i}
            className={cn(
              "w-[3px] rounded-[1px]",
              i === 0 ? "h-[5px]" : i === 1 ? "h-[8px]" : "h-[11px]",
              i < confidenceBars ? confidenceBarClass : "bg-border",
            )}
          />
        ))}
      </span>
    ) : null;

  return (
    <section className="card flex flex-col gap-[15px]">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-[11px]">
          {/* THE SHARED TILE, and it is the grip. This head is hand-rolled because the
            reliability popover hangs in its reading line, and along the way it drew its own
            27px span — so this card had no drag handle at all while the twelve using
            `CardHeader` did. Not "hard to find": absent. */}
          <CardTile icon={TrendingUp} />
          <div>
            <p className="font-serif text-[17px] leading-[1.2] text-text-primary [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]">
              {t("forecast.title")}
            </p>
            {/* Her head is TWO lines: the title, and under it WHAT is being forecast plus the
              date it lands on. Ours put the period in the title and had no subtitle at all, so
              the word saying what is projected stood nowhere on the card.
              AND THE WORD FOLLOWS THE FIGURE. This line said "vermogen" from the day it was
              written, and the note left here then — "the day the value changes, this word
              changes" — is exactly what did not happen: the answer became the payment account on
              the owner's ruling of 2026-08-04 and the noun stayed behind, so the card projected a
              balance under the word for net worth. Measured on the running board, six days later.
              It is the same variable that picks the figure, so the two cannot part again. */}
            <CardDetail className="mt-[2px] text-[11.5px] leading-[normal] text-text-muted">
              {t(answersBalance ? "forecast.subtitleWhatBalance" : "forecast.subtitleWhat", {
                date: endDateLabel,
              })}
            </CardDetail>
          </div>
        </div>
        {/* CASE 2 — AN INDICATOR, NOT A CONTROL. Her correction of 16 August: the three bars are
          read, never pressed, so the argument for reserving a place beside them does not hold —
          nothing is lost while the pointer is on the card. They share one 24px box with the ⋯
          and cross-fade over `--t-vinger`, which is the same shape as A5's tile and its drag
          dots. Nothing is reserved, so nothing shifts. */}
        <div className="relative grid h-[24px] w-[24px] flex-none place-items-center">
          <span className="col-start-1 row-start-1 transition-opacity duration-[var(--t-kaart)] group-hover/card:opacity-0">
            {confidenceMark}
          </span>
          <span className="col-start-1 row-start-1 opacity-0 transition-opacity duration-[var(--t-kaart)] group-hover/card:opacity-100">
            <BoardCardMenu />
          </span>
        </div>
      </div>

      {/* The four states touch the body only — the head above renders identically in all of them,
        so nothing above the answer moves when the data lands. */}
      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {errored ? (
        /* ── Error ── warn, not danger, and only with nothing to show: `dataUpdatedAt` is the
          query's own record of when the card last had an answer. */
        <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
      ) : skeleton ? (
        /* ── Loading ── two row bars for a card that will show three rows: the skeleton promises a
          shape, not a row count. What it replaced drew eight bars including a 16px block and a
          10px button, which is a picture of a card rather than a card arriving. */
        <CardSkeleton />
      ) : data && data.based_on_months > 0 ? (
        /* `hasData` spelled out, because the ternary has to narrow `data` for the block below.
          One flex item carries the dim so a refresh fades the whole answer at once; it repeats
          the card's own 17px gap, so the blocks sit exactly where they did without it. */
        <div
          className={cn(
            "flex flex-col gap-[17px]",
            dimmed && "opacity-60 transition-opacity duration-[var(--t-vinger)]",
          )}
        >
          {/* The shared answer zone: one size across every card. This card drew its own at 32px
            with its own tracking, and wrapped the delta in a tinted badge — a pill inside the
            reading line, where the rest of the dashboard keeps a plain line and MARKS the part
            that carries the news. */}
          <CardAnswer
            value={formatEur(answerEnd, "sum")}
            note={
              <>
                {/* Anchor: the end of the CURRENT month. /dashboard/forecast takes no date
                  parameters — it projects from today_local() to the last day of this month — so
                  the dashboard period picker does not move this card, and the reading line says
                  which period it does answer for (R18). */}
                {t("forecast.throughDate", { date: endDateLabel })}
                {" · "}
                {/* PROGNOSE IS COLOURLESS — her line, and the reason is that this card is a
                  projection: a green figure here says "good" about something that has not
                  happened. The sign carries the direction, as everywhere else. */}
                {/* SAYS WHAT THE FIGURE IS. `projectedDelta` is the projected end-of-month
                  balance minus the balance TODAY — what is still to come this month — and the
                  sentence beside it read "compared with last month", which is a different
                  comparison the card never computes. And the plus was hand-built with `>= 0`, so
                  a month with nothing left to come printed "+€ 0,00"; `showPlus` puts one only
                  above zero, which is the rule the formatter exists to carry. */}
                <span className="tabular text-text-secondary">
                  {formatEur(projectedDelta, "row", undefined, true)}
                </span>{" "}
                {t("forecast.answerStillToCome")}
                {startAsOf && (
                  <>
                    {" · "}
                    {t("kpi.netWorthAsOf", { date: formatDate(startAsOf) })}
                  </>
                )}
                {data.based_on_months > 0 && confidence != null && (
                  <>
                    {" · "}
                    {/* The popover hangs on the WORD, not on a control 200px away. A percentage
                      with no provenance is a figure to distrust, so the explanation has to be
                      reachable from where the percentage is read. */}
                    <Popover open={confidenceOpen} onOpenChange={setConfidenceOpen}>
                      <PopoverTrigger asChild>
                        <button
                          type="button"
                          onMouseEnter={openConfidencePopover}
                          onMouseLeave={closeConfidencePopoverSoon}
                          onFocus={openConfidencePopover}
                          onBlur={closeConfidencePopoverSoon}
                          className="cursor-help underline decoration-dotted decoration-from-font underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]"
                        >
                          {t("forecast.confidenceWord")}
                        </button>
                      </PopoverTrigger>
                      <PopoverContent
                        align="start"
                        sideOffset={8}
                        className="w-[min(95vw,340px)] p-3"
                        /* THE SECOND LOOP, and it needs no mouse at all. Radix moves focus into
                          the panel when it opens; that blurs the word, `onBlur` schedules the
                          close, the panel unmounts, Radix hands focus BACK to the word, `onFocus`
                          opens it again. A hover popover must not take the focus — the reader is
                          pointing, not tabbing, and the keyboard path (focus the word, read the
                          panel through `aria-describedby`) does not want it either. */
                        onOpenAutoFocus={(e) => e.preventDefault()}
                        onCloseAutoFocus={(e) => e.preventDefault()}
                        onMouseEnter={openConfidencePopover}
                        onMouseLeave={closeConfidencePopoverSoon}
                      >
                        {confidenceDetail}
                      </PopoverContent>
                    </Popover>{" "}
                    {/* THE UNIT IS THE GRIP (#893, her rule of 20 September 2026): the `%` opens
                      the figure's own panel — the four factors, their weights, the score — the
                      way the euro sign does on a money figure. The word beside it keeps its own
                      popover: that one explains the projection, not the number. */}
                    <ExplainableUnit
                      trace={data.confidence_trace}
                      figure="confidence.v2"
                      value={String(confidencePct)}
                      unit="%"
                      label={t("figures.explain", { name: t("forecast.confidenceWord") })}
                      panelId="figure-panel-confidence"
                      className="tabular font-semibold text-text-primary"
                    />
                  </>
                )}
              </>
            }
          />

          {/* HER TREND LINE — 66px, and the backend built the data for it: `daily_actuals` is
            described in the endpoint as "sparkline for elapsed days" and had no consumer in the
            whole frontend. Solid to today, dashed onward, a dot on today, and an axis that names
            the three points a reader needs. A line without height has no direction, so the height
            is fixed and the stroke is kept at 1.6 regardless of the aspect the box takes.

            This REPLACES two blocks she does not have: three basis rows and a month-progress bar.
            The progress bar is the plainer of the two to lose — it measures the CALENDAR, not the
            money, and the same figure already stands on Veilig om uit te geven as "% of the month
            gone". Two cards counting the days is one card too many. */}
          {trend.length > 1 && (
            /* R17's shape class "66px · lijn", at the bottom — see globals.css for the grammar
               of `data-vorm`. One shape token, one placement token. */
            <div className="flex flex-col gap-[6px]" data-vorm="lijn onder">
              <svg
                viewBox="0 0 300 70"
                preserveAspectRatio="none"
                className="block h-[66px] w-full"
                role="img"
                aria-label={t("forecast.trendAria")}
              >
                {/* UNDER both lines, so the dashed stroke reads on top of its own band. */}
                {cone && <path d={cone} fill="rgb(var(--c-text-muted))" fillOpacity="0.12" />}
                <path
                  d={trendPast}
                  fill="none"
                  stroke="rgb(var(--c-text-muted))"
                  strokeWidth="1.6"
                  vectorEffect="non-scaling-stroke"
                />
                <path
                  d={trendFuture}
                  fill="none"
                  stroke="rgb(var(--c-text-muted))"
                  strokeWidth="1.6"
                  strokeDasharray="3.5 3"
                  vectorEffect="non-scaling-stroke"
                />
                <circle cx={todayX} cy={todayY} r="2.5" fill="rgb(var(--c-text-primary))" />
              </svg>
              {/* "VANDAAG" STANDS WHERE TODAY IS. Her note on these three anchors is that the
                middle one is the whole point: "zonder het middelste weet je niet waar de lijn
                ophoudt met meten en begint met voorspellen. Dat onderscheid IS de kaart."
                It was pinned to the centre by `justify-between` while the boundary it names sits
                at elapsed/total, then positioned to follow that boundary — and the positioning is
                what made it collide: from about the 20th it slides over the end-of-month label,
                every month, in the days the forecast is read most.
                HER RULING OF 23 AUGUST: the word goes. Two labels for two ends. Nothing is lost —
                that the dot is today is already said three times over, by the line stopping, the
                dash beginning, and the dot itself sitting on that point. Explicitly NOT: shrink
                it, let it dodge, or show it only before the 20th — that removes the collision and
                keeps the surplus, and a label that appears one week and not the next reads worse
                than no label. */}
              <CardDetail className="flex items-baseline justify-between text-[10.5px] text-text-muted">
                <span>{monthStartLabel}</span>
                <span>{endDateLabel}</span>
              </CardDetail>
            </div>
          )}

          {/* Her foot is a BOX on the elevated ground with an ⓘ, not a hairline with a verdict in
            bold. The verdict is gone with it, and it was worse than loud: `isHealthy` reads
            `projected_net` — the month's result — while the answer above is the projected net
            worth. It passed judgement on a figure that appears nowhere on the card. */}
          <CardDetail className="flex items-start gap-[8px] rounded-[9px] bg-bg-elevated px-[12px] py-[10px]">
            <Info
              size={13}
              strokeWidth={stroke16(1.3)}
              className="mt-[2px] flex-none text-text-muted"
            />
            {/* `pretty` keeps the figure with the words it belongs to: this line broke on "9.4%",
              which left a percentage alone on the second line with nothing naming it. */}
            <span className="text-[11.5px] leading-[1.5] text-text-secondary [text-wrap:pretty]">
              {t("forecast.basedOnAndRate", { count: data.based_on_months, pct: savingsRate })}
            </span>
          </CardDetail>
        </div>
      ) : isLoading ? null : (
        /* ── Empty ── one muted line, and it says WHEN the projection arrives rather than that
          there is none. No € 0,00 in 30px: a zero is a measurement and this is an absence. No
          action either — only a completed month can hurry this, and nothing the reader presses
          makes a month go by. The card simply gets shorter. */
        <CardEmpty>{t("forecast.emptyMechanism")}</CardEmpty>
      )}
    </section>
  );
}
