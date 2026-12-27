"use client";

import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Activity, ChevronLeft, ChevronRight } from "lucide-react";
import { useDailySpend } from "@/hooks/queries/dashboard";
import { useFirstWholeMonth } from "@/hooks/use-api";
import { cn, formatDate, formatEur, toIsoDate } from "@/lib/utils";
import { installationToday } from "@/lib/dates";
import { getBaseCurrency } from "@/lib/installation-region";
import { allocateMinor, amountOf, divideMinor, minorOf, subMinor, sumAmounts } from "@/lib/money";
import { useT, useI18n } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { CardEmpty, CardSkeleton, CardStale } from "@/components/dashboard/card-states";
import { ErrorState } from "@/components/dashboard/error-state";
import { CardHeader } from "@/components/ui/card-header";
import { CardDetail } from "@/components/ui/card-detail";
import {
  CardDrawer,
  CardDrawerTrigger,
  drawerOpenCardClass,
  useCardDrawer,
} from "@/components/ui/card-drawer";
import { useRestMode } from "@/hooks/use-rest-mode";
import { stroke16 } from "@/lib/icon-stroke";
import type { DashboardPeriodFilter } from "@/lib/types";
import { useDismissable } from "@/lib/use-dismissable";
import {
  MAX_SPAN_DAYS,
  buildWindow,
  coveredDays,
  perElapsedDay,
  resolveBounds,
} from "@/components/dashboard/spend-pulse-window";
import { busiestWeekday, WEEKDAY_MIN_TURNS } from "@/components/dashboard/spend-pulse-cycle";

interface SpendPulseProps {
  period: DashboardPeriodFilter;
  periodLabel: string;
}

interface Day {
  iso: string;
  date: Date;
  total: number;
  count: number;
  /** After today: not "nothing spent", but "not happened yet". Drawn as nothing at all. */
  future: boolean;
}

/**
 * The strip's material — the neutral ladder, not the heat ramp.
 *
 * This card used to be a calendar heat grid, and the objection to it was structural rather than
 * decorative: Trends is already a grid of cells from the same five-step ramp, so at a glance the
 * two cards had the SAME grammar and only their axes told them apart. On a year they converge
 * completely — twelve columns beside twelve columns. Bars answer a different question in a
 * different shape: Uitgavenpatroon is about the cycle that repeats, Trends about the line that
 * keeps going.
 */
const BAR = "rgb(var(--h2))";
const BAR_PEAK = "rgb(var(--h5))";
const BAR_HAIR = "inset 0 0 0 1px rgb(var(--h4))";

/** Her band. Bars are a PERCENTAGE of it, so they shrink with it instead of running out of it. */
const BAND = 93;

/**
 * How many bars the strip aims for, and the grains it is allowed to use.
 *
 * 120 rather than "as many as fit": the card's width is not knowable here (it changes with the
 * board, the viewport and rest mode), and a drawing whose grain depended on a measurement would
 * change under a reader resizing a window. 120 bars leave ≥ 3px per bar on a 400px card, which is
 * narrower than this card has ever been rendered.
 *
 * The steps are calendar grains, not `ceil(n / 120)`: a bar spanning 1, 7, 14, 28, 91, 182 or 365
 * days is a unit a reader can name, and 5-day or 11-day bars are not. The last step caps the grain
 * at a year, which covers the window module's 11 000-day ceiling at 31 bars.
 */
const BAR_TARGET = 120;
const BUCKET_STEPS = [1, 7, 14, 28, 91, 182, 365] as const;

function isoDate(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export const SpendPulse = memo(function SpendPulse({ period, periodLabel }: SpendPulseProps) {
  const t = useT();
  const { tList } = useI18n();
  const WEEKDAYS = tList("spendPulse.weekdays");

  // Independent month offset (0 = follow parent period, negative = past months)
  const [monthOffset, setMonthOffset] = useState(0);

  // Compute overridden period when offset != 0
  const activePeriod = useMemo((): DashboardPeriodFilter => {
    if (monthOffset === 0) return period;
    const today = installationToday();
    const y = today.getFullYear();
    const m = today.getMonth() + 1 + monthOffset; // may be 0 or negative
    const target = new Date(y, m - 1, 1);
    const lastDay = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate();
    const from = `${target.getFullYear()}-${String(target.getMonth() + 1).padStart(2, "0")}-01`;
    const to = `${target.getFullYear()}-${String(target.getMonth() + 1).padStart(2, "0")}-${String(lastDay).padStart(2, "0")}`;
    return { from_date: from, to_date: to };
  }, [monthOffset, period]);

  const activeLabel = useMemo(() => {
    if (monthOffset === 0) return periodLabel;
    const today = installationToday();
    const target = new Date(today.getFullYear(), today.getMonth() + monthOffset, 1);
    return new Intl.DateTimeFormat(getActiveBcp47(), { month: "long", year: "numeric" }).format(
      target,
    );
  }, [monthOffset, periodLabel]);

  const { data, isFetching, isError, refetch, dataUpdatedAt } = useDailySpend(activePeriod);
  /* WHERE THE LEDGER STARTS, which is what makes a per-day figure an average rather than a
     division. `/dashboard/daily-spend` cannot answer it — it returns only days that carry a
     charge, so its first row is the first day you SPENT, not the first day you had an account.
     The server names the first day of the cashflow filter those days are counted on (#1975); the
     date range counts every account, so a hand-kept row stretched the average back over days the
     figures never saw. One cache entry with the band's whole month, so no second request. */
  const firstDay = useFirstWholeMonth().data?.cashflow_first_day;
  const ledgerStart = useMemo(
    () => (firstDay ? new Date(`${firstDay}T00:00:00`) : null),
    [firstDay],
  );

  /**
   * One row of days, in order — the shape the strip actually is.
   *
   * The backend `/dashboard/daily-spend` endpoint aggregates expenses per day (excludes internal
   * transfers and positive amounts, keyed on the booking date — the date the period and the
   * Expenses KPI count on, so every row lies inside the period, #1708). Days with no charge are
   * absent from that list and are filled in here as zero, because a gap in the strip has to be a
   * MEASURED zero rather than a missing bar. A day the server withheld stays `null`.
   */
  const spendWindow = useMemo(() => {
    const now = installationToday();
    const rows = data?.days ?? [];
    return buildWindow(rows, resolveBounds(rows, activePeriod, now), now, MAX_SPAN_DAYS);
  }, [data, activePeriod]);

  /**
   * TWO ARRAYS, AND THE SPLIT IS THE WHOLE REPAIR.
   *
   * `allDays` is the PERIOD — every figure on this card is a sum over it. `bars` is the DRAWING,
   * and it now covers the same period at a coarser grain instead of showing part of it at a fine
   * one. Nothing below reads `bars`: every amount, average, peak and weekday figure is computed
   * from `past`, which comes from `allDays`. Bucketing therefore cannot reach a number.
   *
   * WHY IT IS BUCKETED AND NO LONGER CAPPED. A flex row cannot be narrower than `gap × (n − 1)`,
   * so at a 2px gap a 564px strip stops fitting at about 283 bars. The old `slice(-STRIP_DAYS)`
   * capped the drawing at 400, which is past that point rather than before it — measured on the
   * demo instance, 30 Aug 2026:
   *
   *     period       bars   card     bar width
   *     one month      30   606px    12px
   *     12M           364   768px     0px
   *     3Y / All      400   840px     0px
   *
   * 768 = 726 + the card's 42px of padding, and 726 = 2 × 363. So the row was pushing its own
   * column wider AND its bars were resolving to nothing: a card that grew and went blank at the
   * same time, for the same reason. The cap could not fix that, because 400 bars is already over
   * the limit; only fewer bars can.
   */
  const allDays = spendWindow.days;

  /**
   * One bar per day while that stays a picture, then per week, per fortnight, and so on.
   *
   * Bucketed from the NEWEST day backwards, so the last bar always ends on the period's last day
   * and a partial bucket falls at the old end — the same rule `spend-pulse-window.ts` follows when
   * it truncates, and for the same reason: the newest days are the ones a reader came for.
   */
  const { bars, bucketSpan } = useMemo(() => {
    const needed = Math.ceil(allDays.length / BAR_TARGET) || 1;
    const span =
      BUCKET_STEPS.find((step) => step >= needed) ?? BUCKET_STEPS[BUCKET_STEPS.length - 1]!;
    /* A DAY BEFORE THE LEDGER IS NOT A MEASURED ZERO EITHER (#1538). It was drawn as the 3px stub
       that means "spent nothing", so on a ledger that began on 23 September the strip opened the
       month with 22 of them: a measurement of days the account did not exist on. The figures
       already stop at the ledger (`coveredDays`, in `stats` below); the drawing now stops there
       too, and such a day gets what a future day gets, its slot and no mark. A day keeps its bar
       when something was spent on it all the same: a card payment made before the first booking
       lands there, and it is real. A bucket loses its mark only when every day in it does, the rule
       `future` follows. */
    const covered = new Set(coveredDays(allDays, ledgerStart).map((d) => d.iso));
    if (span === 1) {
      return {
        bars: allDays.map((d) => ({
          key: d.iso,
          date: d.date,
          total: d.total,
          future: d.future,
          beforeLedger: !covered.has(d.iso) && !((d.total ?? 0) > 0),
        })),
        bucketSpan: 1,
      };
    }
    const out: {
      key: string;
      date: Date;
      total: number | null;
      future: boolean;
      beforeLedger: boolean;
    }[] = [];
    for (let end = allDays.length; end > 0; end -= span) {
      const slice = allDays.slice(Math.max(0, end - span), end);
      const last = slice[slice.length - 1]!;
      out.unshift({
        key: last.iso,
        date: last.date,
        // A future day contributes nothing rather than zero-that-looks-measured; a bucket the
        // period only reaches part-way into still draws what has actually happened in it. A
        // withheld day (#1708) makes its bucket unknown: no mark, as the day itself gets none.
        total: slice.reduce<number | null>(
          (sum, d) =>
            d.future ? sum : sum === null || d.total === null ? null : sum + Math.max(0, d.total),
          0,
        ),
        future: slice.every((d) => d.future),
        beforeLedger: slice.every((d) => !covered.has(d.iso) && !((d.total ?? 0) > 0)),
      });
    }
    return { bars: out, bucketSpan: span };
  }, [allDays, ledgerStart]);

  // The base the answer names (#1850): the region's may still be the euro while `/region` is out.
  const base = data?.base_currency ?? getBaseCurrency();
  const stats = useMemo(() => {
    /* TWO LISTS, AND THE SECOND IS THE REPAIR. `elapsed` is every day of the period that has
       happened; `past` is the part of it the ledger covers. Everything below divides, counts or
       averages over `past`, so no figure on this card is stretched across days before the account
       existed — while `total` is unaffected, because the days that drop all carry zero.

       Before this, "gemiddeld per dag" over twelve months on a three-day-old ledger printed € 0,
       and the note beside it said "361 dagen zonder uitgave" about days nobody could have spent
       on. The axis under the strip named the window; the answer did not. */
    const elapsed = allDays.filter((d) => !d.future);
    const past = coveredDays(elapsed, ledgerStart);
    /* A WITHHELD DAY (#1708) — an amount in a currency with no rate — is neither spend nor a day
       without spending. Every figure over the period is withheld with it (the server's
       `any_unmeasured`): the total, the average per day, the peak and the weekday answer print the
       dash or nothing, never a figure over the days that happened to be measured. Only the
       drawing's scale reads `measured`, because it scales bars that are drawn. */
    const measured = past.filter((d): d is Day => d.total !== null);
    const unmeasured = measured.length < past.length;
    const total = unmeasured
      ? null
      : sumAmounts(
          measured.map((d) => Math.max(0, d.total)),
          base,
        );
    const max = measured.reduce((m, d) => Math.max(m, d.total), 0);
    /**
     * R33 — THE FRACTURE RULE. Her v4.22, and it is a RESCALE, not a warning.
     *
     * When one day dwarfs the month, scaling to it turns every other day into a hairline and the
     * strip stops being a picture of the month: her own case is one day of 27.4K against thirty
     * days under 900. Below the threshold the scale becomes the SECOND day, the peak runs to the
     * full band, and the peak carries a break mark so the reader is told the bar was cut.
     *
     * 0.20 WAS NOT A GUESS, and she undersold it to us: her `regels-waarom.md` derives it from the
     * band — a fifth of 93px is 19px, and under 19px you can no longer weigh the second bar
     * against a third by eye. We measured 99 months of real data against it and the number held;
     * the sorted ratios jump from 0.133 straight to 0.232, so every threshold between 0.15 and
     * 0.23 selected the identical eight months.
     *
     * A THIRD SINCE 14 SEPTEMBER 2026 — the owner, looking at August on the running board: one
     * bar and hairlines. Measured before the number moved: August's second day is 0.246 of its
     * biggest, so her rule kept the true scale and drew the second bar at 23px, the third at 16,
     * the median day at 7 — the fifth protects the second bar and nothing under it. At a third
     * the second bar has to reach 31px before the true scale is kept; July (0.212) and May
     * (0.187) break with it. His words: "die threshold moet anders dat hij sneller dat tekentje
     * gebruikt om meer dynamische staven te krijgen." Recorded in design-system.md; hers to
     * revisit.
     *
     * A COPY before sorting. `past` is memo state and leaves this hook as `stats.past`; sorting it
     * in place would silently reorder the strip's own day list. `.map` already makes a new array —
     * the point is that it must, and that is why it is written this way rather than `past.sort`.
     */
    const second =
      measured
        .map((d) => d.total)
        .filter((v) => v > 0)
        .sort((a, b) => b - a)[1] ?? 0;
    const breaks = second > 0 && second / max < 1 / 3;
    const scale = breaks ? second : max;
    // Per ELAPSED day, not per day that happened to have a charge: the question is "what does a
    // day of mine cost", and the days you spent nothing on are days too. Dividing by the active
    // days only flatters the figure, and by a different amount every month.
    //
    // THE RULE MOVED INTO `perElapsedDay` AND THIS LINE NOW CALLS IT. The arithmetic is identical
    // — `total` is the sum over `past` and `past` is `allDays` without the future ones — but the
    // rule was stated only here, in a comment, and the phone's copy of this card broke it: it
    // divided by the days that carried a charge and printed € 52 where this printed € 5.
    const perDay = perElapsedDay(past, base);
    // `=== 0`, so a withheld day (null) is not counted as a day without spending (#1708).
    const zeroDays = past.filter((d) => d.total === 0).length;
    const peak = unmeasured
      ? null
      : measured.reduce<Day | null>((p, d) => (p && p.total >= d.total ? p : d), null);

    // Weekday averages — the cycle, which is the thing this card knows that Trends does not.
    // A weekday holding a withheld day has no average (null): its column gets no bar (#1708).
    const sum = [0, 0, 0, 0, 0, 0, 0];
    const n = [0, 0, 0, 0, 0, 0, 0];
    const withheld = [false, false, false, false, false, false, false];
    for (const d of past) {
      const k = (d.date.getDay() + 6) % 7; // Mon = 0
      if (d.total === null) withheld[k] = true;
      else sum[k] = sumAmounts([sum[k], Math.max(0, d.total)], base) ?? Number.NaN;
      n[k] = (n[k] ?? 0) + 1;
    }
    const mean = (v: number, count: number) => {
      const minor = minorOf(v, base);
      return minor === null ? Number.NaN : amountOf(divideMinor(minor, count));
    };
    const avg = sum.map((v, k) => (withheld[k] ? null : (n[k] ?? 0) ? mean(v, n[k]!) : 0));
    const maxAvg = Math.max(0, ...avg.filter((v): v is number => v !== null));
    // A HABIT NEEDS THE CYCLE TO HAVE COME ROUND MORE THAN ONCE. On a three-day ledger the
    // window holds one of each weekday, every average IS its single day, and the largest of them
    // was printed as "the busiest day". The floor is on the weakest weekday rather than on the
    // winner, and it lives in `spend-pulse-cycle.ts` where it has its own cases. With a day
    // withheld the withheld weekday could be the busiest, so there is no answer to give.
    const cycle = unmeasured ? null : busiestWeekday(sum, n);
    const busiest = cycle ? cycle.index : -1;
    /* AND THE HISTOGRAM WAITS FOR THE SAME FLOOR (#1687). Measured on a fresh instance with the
       board full: three days of ledger drew a bar for each weekday seen once, every bar one day
       wearing the word average. The floor is the turns themselves rather than `cycle`, so a
       withheld day on a long window still draws the histogram, without its weekday's bar (#1708).
       NOT ONLY ON DAY ONE: `n` counts the period's covered days, not the ledger's age, so on the
       running month the histogram is absent from the 1st to the 13th on every installation, as
       the busiest-day sentence already was. A single day is no average on any ledger. */
    const cycleTurned = n.every((count) => count >= WEEKDAY_MIN_TURNS);

    // What the busiest weekday costs ABOVE an average day of this period, over every time it came
    // round: its own spend less its days' share of the total, Σ − n × total / days, rounded once
    // (#1850). Rounding both averages first multiplied each rounding by n: €261 for €260 a year.
    const weekdaySpend = busiest >= 0 ? minorOf(sum[busiest], base) : null;
    const periodSpend = minorOf(total, base);
    const weekdayDays = n[busiest] ?? 0;
    const busiestExcess =
      weekdaySpend !== null && periodSpend !== null
        ? Math.max(
            0,
            amountOf(
              subMinor(
                weekdaySpend,
                allocateMinor(periodSpend, [weekdayDays, past.length - weekdayDays])[0]!,
              ),
            ),
          )
        : 0;

    // SETTLED, and both sides now agree. Her drawer used to cut the month into blocks of exactly
    // seven days from the 1st regardless of weekday — four July weeks that exist on no calendar —
    // while her own dataset anchored on Monday. She ruled the calendar-week reading correct and
    // repaired her reference in v4.18: July gives 344 / 512 / 601 / 445 on w27–w30 there too.
    // Weekly totals, for the drawer — bucketed by the CALENDAR week each day falls in, not in
    // chunks of seven from the period's first day. The label is an ISO week number, so a chunk
    // that started on a Wednesday was named after the week its first day sat in while carrying
    // four days of the next one. `days` is how many elapsed days the bucket actually holds:
    // without it, a first or last week the period only reaches part-way into reads as a quiet
    // week beside the full ones.
    const weeks: { label: string; total: number | null; days: number }[] = [];
    let weekKey = "";
    for (const d of past) {
      const monday = new Date(d.date);
      monday.setDate(monday.getDate() - ((d.date.getDay() + 6) % 7));
      const key = isoDate(monday);
      let week = weeks[weeks.length - 1];
      if (!week || key !== weekKey) {
        week = { label: `w${isoWeekNumber(d.date)}`, total: 0, days: 0 };
        weeks.push(week);
        weekKey = key;
      }
      // A week holding a withheld day is withheld: the dash, and no fill in its track (#1708).
      week.total = sumAmounts([week.total, d.total === null ? null : Math.max(0, d.total)], base);
      week.days += 1;
    }

    return {
      past,
      total,
      max,
      /* `scale` is the DENOMINATOR the strip draws against; `max` stays the true peak and is what
         every printed figure on this card uses. The two are the same number except when R33 fires,
         and keeping them separate is what stops a rescale from ever reaching an amount. */
      scale,
      breaks,
      perDay,
      zeroDays,
      peak,
      avg,
      maxAvg,
      cycleTurned,
      busiest,
      busiestExcess,
      weeks,
      /* The ISO of the first day the figures actually rest on, and ONLY when the chosen period
         reaches back further than that. It is what turns "average per day" into "average per day
         since 28 aug" — the answer naming its own window, the way the axis note names the
         drawing's. Null when the window and the data start together, because then the period
         label above the card already says it. */
      narrowedFrom: past.length > 0 && past.length < elapsed.length ? past[0]!.iso : null,
    };
  }, [allDays, ledgerStart, base]);

  /**
   * The denominator the strip draws against.
   *
   * At one bar per day this is her R33 rescale, untouched. Bucketed it is simply the largest
   * bucket, with NO fracture: R33 exists because a single day can dwarf a month, and a week's
   * total has already absorbed that. Extending a rule she derived for day bars to buckets is her
   * call, not this file's — so it is not extended.
   */
  const draw = useMemo(
    () =>
      bucketSpan === 1
        ? { scale: stats.scale, max: stats.max, breaks: stats.breaks }
        : (() => {
            const max = bars.reduce(
              (m, b) => (b.future || b.total === null ? m : Math.max(m, b.total)),
              0,
            );
            return { scale: max, max, breaks: false };
          })(),
    [bars, bucketSpan, stats.scale, stats.max, stats.breaks],
  );

  const busiestName = useMemo(() => {
    if (stats.busiest < 0) return null;
    // Monday = Jan 6, 2025 (a known Monday)
    const ref = new Date(2025, 0, 6);
    ref.setDate(ref.getDate() + stats.busiest);
    return new Intl.DateTimeFormat(getActiveBcp47(), { weekday: "long" }).format(ref);
  }, [stats.busiest]);

  /* The shared date rule, not a private Intl instance. This one never added a year, where
     `formatDate` adds one exactly when the date is NOT in the current year (R13) — so a peak
     from last December read identically to one from this December. It also carries the guard
     that keeps the month a NAME in the five locales where `month: "short"` yields digits. */
  const dayMonth = useMemo(() => ({ format: (d: Date) => formatDate(toIsoDate(d)) }), []);
  const weekdayLong = useMemo(
    () => new Intl.DateTimeFormat(getActiveBcp47(), { weekday: "long" }),
    [],
  );

  // "Has an answer" is not the same as "has figures": a period that genuinely holds no expenses
  // has answered, and must reach the empty state rather than sit under a skeleton.
  const hasAnswer = data !== undefined;
  // A withheld total is a period with spending in it, not an empty one (#1708).
  const hasFigures = hasAnswer && (stats.total === null || stats.total > 0);
  // `isFetching`, not `isLoading`: TanStack sets `isLoading` only while there is no data at all,
  // so a REFRESH over an existing strip would never reach the gate and the 60% dim could not
  // happen. `isFetching` covers both, and the gate itself splits first fill from refresh.
  const { skeleton, dimmed } = useSkeletonGate(isFetching, hasAnswer);

  // A failed refresh that left the strip on screen keeps it, with the line saying when (#2087).
  const { errored, showStale } = useStaleFallback(isError, hasFigures);

  const { open: statsOpen, toggle: toggleStats, close: closeStats } = useCardDrawer("spend-pulse");
  /* The trigger has to NAME what it opens: `aria-expanded` alone tells a screen-reader user
     THAT something opened and never WHAT, so the announcement stops at "expanded" and the
     panel it refers to cannot be reached from there. A literal id, not `useId()` — the
     drawer key is already unique per card and there is exactly one of each on the board. */
  const statsId = "spend-pulse-drawer";
  const sectionRef = useRef<HTMLElement>(null);
  const { rest } = useRestMode();

  // R17: the stepper is detail, but hiding it is not enough — it owns a STATE, and this card
  // shows that state in its subtitle (stepped back, the head reads "March 2026" instead of the
  // dashboard's period). Left standing, rest would strand the reader in a month with no visible
  // way back and every figure on the card quietly about the wrong one. So the switch resets it.
  // The weekly panel goes with it: it would otherwise spring open again on the way out of rest.
  useEffect(() => {
    if (!rest) return;
    setMonthOffset(0);
    closeStats();
  }, [rest, closeStats]);

  // Same as safe-to-spend: correct already, and now depth-aware through the shared hook.
  useDismissable({ open: statsOpen, onClose: closeStats, inside: [sectionRef] });

  // Where "today" sits along the strip, as a percentage — only while the period is still running.
  const elapsed = bars.filter((b) => !b.future).length;
  const todayPct =
    elapsed > 0 && elapsed < bars.length ? ((elapsed - 0.5) / bars.length) * 100 : null;

  return (
    <section
      ref={sectionRef}
      id="spend-pulse"
      /* Her SECOND card measure (G4), now one class instead of four overrides here.

        16, and MEASURED rather than remembered: her card declares `gap:16px` and her blocks sit
        16 apart. A comment here used to say hers was 14 and ours the mistake, which is how the
        body wrapper below came to carry 14 — the card was right and the layer inside it was not,
        so the numbers disagreed while both looked deliberate. */
      className={cn("card card-wide flex flex-col gap-[16px]", drawerOpenCardClass(statsOpen))}
    >
      {/* R17: the subtitle STAYS. It is not a qualifier but the period the strip covers — R18's
        anchor — and it is the one place the stepped month is stated, which is why the stepper's
        state has to reset with the switch rather than merely disappear. */}
      <CardHeader
        iconSize={14}
        /* No margin. This is a flex item in a card that already declares its own gap, so a
          margin ADDS to it — the space under the head measured 28 and 26 against her 16
          and 14, and the answer sat ten pixels low on both wide cards. These were the only
          two CardHeader className overrides on the board. */
        icon={Activity}
        title={t("spendPulse.title")}
        // Her subtitle is the card's own reading line, not the period — the period moved to the
        // header, and repeating it on nine cards was what freed the subtitles to say what the
        // card DOES. The exception is a reader who stepped the card off the dashboard's period:
        // then the month IS the thing that needs saying, and it comes back until they step home.
        subtitle={monthOffset === 0 ? t("spendPulse.subtitle") : activeLabel}
        action={
          /* Month navigation — R17: DETAIL. A stepper is a scope switch, and one that walks the
            card off the period the dashboard is set to is the first thing rest takes away.
            The marker carries the head's OWN action spacing (flex/gap-1.5), because these three
            buttons had no element of their own: grouping them without it would collapse the 6px
            between them to nothing. */
          <CardDetail className="flex items-center gap-1.5">
            <button
              onClick={() => setMonthOffset((o) => o - 1)}
              className="grid h-[24px] w-[24px] place-items-center rounded-[9px] border border-[color:var(--ctl-line)] bg-ctl-bg text-text-muted transition-colors hover:bg-ctl-bg-hover"
              title={t("spendPulse.prevMonth")}
            >
              <ChevronLeft size={8} strokeWidth={stroke16(1.8)} />
            </button>
            <button
              onClick={() => setMonthOffset(0)}
              disabled={monthOffset === 0}
              className="w-[14px] rounded text-center text-[11.5px] text-text-muted transition-colors disabled:cursor-default disabled:opacity-[var(--disabled-opacity)] hover:bg-bg-elevated"
              title={t("spendPulse.currentPeriod")}
            >
              {monthOffset === 0 ? "●" : "○"}
            </button>
            <button
              onClick={() => setMonthOffset((o) => Math.min(0, o + 1))}
              disabled={monthOffset === 0}
              className="grid h-[24px] w-[24px] place-items-center rounded-[9px] border border-[color:var(--ctl-line)] bg-ctl-bg text-text-muted transition-colors hover:bg-ctl-bg-hover disabled:opacity-[var(--disabled-opacity)]"
              title={t("spendPulse.nextMonth")}
            >
              <ChevronRight size={8} strokeWidth={stroke16(1.8)} />
            </button>
          </CardDetail>
        }
      />

      <div className="flex flex-1 flex-col">
        {/* Figures a failed refresh kept, and when they were last true (#2087). */}
        {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
        {errored ? (
          <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
        ) : skeleton ? (
          <CardSkeleton />
        ) : !hasFigures ? (
          hasAnswer ? (
            /* EMPTY — the mechanism, not the absence. The one action that hurries it along is
               the one the reader themselves caused: stepped back into a month with nothing in
               it, the way out is the stepper's own reset, so it is offered here as well. */
            <CardEmpty
              action={
                monthOffset !== 0 ? (
                  <button
                    type="button"
                    onClick={() => setMonthOffset(0)}
                    className="inline-flex items-center gap-1.5 rounded-[9px] border border-[color:var(--ctl-line)] bg-ctl-bg px-[10px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover"
                  >
                    {t("spendPulse.currentPeriod")}
                  </button>
                ) : undefined
              }
            >
              {t("spendPulse.emptyMechanism")}
            </CardEmpty>
          ) : null
        ) : (
          <div
            /* 16, the card's own gap. Her four blocks — the figure, the strip, the weekday row and
              the busiest-day line — are DIRECT children of the card and take its 16px. Ours sit one
              level down in this wrapper, so the wrapper has to repeat the number; at 14 every block
              in the card sat two pixels tighter than she draws it. The 14 that stays is the one
              INSIDE the weekday row, where her markup really does say 14. */
            /* 13, the same measure Geldstroom now carries — these two stand in one row and
              their inner rhythm has to match or the pair reads as two systems. Hers is 13 on both,
              measured on the v4.32 ijkpunt. */
            className={cn("flex flex-col gap-[13px]", dimmed && "opacity-60 transition-opacity")}
          >
            {/* THE ANSWER: what a day of this period costs, with the period's total on the same
              baseline to its right. Two figures, one line — the average is the answer and the
              total is the ground it is measured against, so putting the total on a line of its
              own would make it look like a second answer. */}
            <div className="flex flex-col gap-[5px]">
              <div className="flex items-baseline justify-between gap-3">
                <span className="num tabular text-[30px] leading-none text-text-primary">
                  {formatEur(stats.perDay, "row")}
                </span>
                <span className="whitespace-nowrap text-[11.5px] leading-[normal] text-text-muted">
                  {t("spendPulse.totalInline")}{" "}
                  {/* The total stays in the BODY face at 600, not the serif: the serif is the
                    answer's face, and a second serif figure on the same line makes two answers
                    out of one. Her markup gives this <b> no font-family at all. */}
                  <b className="tabular font-semibold text-text-secondary">
                    {formatEur(stats.total, "row")}
                  </b>
                </span>
              </div>
              {/* R18's clause budget cannot run here — the line is JSX (the peak amount takes
                its own weight), and CardAnswer only sheds clauses from a list of strings. What
                it CAN have is the ceiling the rule ends on: three lines, then stop. Without it
                this line grew to as many lines as it needed and pushed the shape down the card.
                The full budget for a JSX line is noted as open; the unbounded growth is not. */}
              {/* AND THE WHOLE LINE IS DETAIL — the owner's ruling of 10 September 2026, which reverses R18 for this
                line: a resting board holds the answer and nothing that explains it. The four
                cards that still spoke in Zen were exactly the four with a reading line.
                The clause ceiling above (three lines, then stop) is untouched and still applies
                to the full card; this decides whether the line is drawn on the resting one. */}
              <CardDetail className="line-clamp-3 text-pretty text-[11.5px] leading-[1.45] text-text-muted">
                {stats.narrowedFrom
                  ? t("spendPulse.perDaySince", { date: formatDate(stats.narrowedFrom) })
                  : t("spendPulse.perDayLabel")}
                {stats.peak && stats.peak.total > 0 && (
                  <>
                    {" · "}
                    {t("spendPulse.peakOn", {
                      amount: formatEur(stats.peak.total, "row"),
                      day: weekdayLong.format(stats.peak.date),
                      date: dayMonth.format(stats.peak.date),
                    })}
                  </>
                )}
                {stats.zeroDays > 0 && (
                  <>
                    {" · "}
                    {stats.zeroDays === 1
                      ? t("spendPulse.zeroDayOne")
                      : t("spendPulse.zeroDays", { count: stats.zeroDays })}
                  </>
                )}
              </CardDetail>
            </div>

            {/* THE STRIP. One bar per day, and three states that must stay distinguishable:
              spent (height by amount), spent nothing (a 3px stub — a measured zero), and not
              yet happened (NO mark at all). An absent mark is the only thing that says "this
              has not happened" without claiming a value; a faint bar would read as a small
              amount, which is exactly the wrong answer about the future.
              Heights are percentages of the band rather than pixels, so when rest clamps the
              band the bars shrink with it instead of running out of the card. */}
            <div className="flex flex-col gap-[5px]">
              <div
                /* R17's shape token, her v4.32 §6: the day strip is this card's shape, the way
                  the stems are Geldstroom's. Same note as there — measured inert on the height,
                  in because the card should declare what its own shape is. */
                data-vorm="staven onder"
                className="flex min-w-0 items-end justify-between gap-[2px]"
                /* A CSS VARIABLE, not a height. R17 clamps this band to 60px in the resting
                  state, and an inline `height` beats any stylesheet rule without !important — so
                  that rule parsed cleanly and applied nothing, and Zen left both wide cards at
                  full height. Handing the value to CSS lets the rest-mode rule win the way it was
                  written to. */
                style={{ "--band": `${BAND}px` } as React.CSSProperties}
                role="img"
                /* THE FRACTURE IS ALSO A SENTENCE. Her mark is a visual confession, and this
                   strip is a single `role="img"` — so without this a reader who cannot see it is
                   told nothing at all about the scale having been cut. Handed back to her as the
                   one thing her rule does not cover. */
                aria-label={[
                  t("spendPulse.ariaStrip", { period: activeLabel }),
                  bucketSpan > 1 ? t("spendPulse.barSpan", { days: bucketSpan }) : "",
                  draw.breaks ? t("spendPulse.ariaBroken") : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
              >
                {bars.map((d) => {
                  // Not happened yet, or before the ledger: a slot and no mark (#1538). Withheld
                  // (#1708): the same — a stub would say "measured, nothing spent".
                  if (d.future || d.beforeLedger || d.total === null) {
                    return <i key={d.key} className="min-w-0 max-w-[12px] flex-1" />;
                  }
                  const isPeak = draw.max > 0 && d.total === draw.max;
                  /* The clamp is not decoration. Once the denominator is the second day, the
                     peak's own ratio is far past 100% and would run out of a fixed-height band. */
                  const pct = d.total
                    ? Math.max((4 / BAND) * 100, Math.min(100, (d.total / draw.scale) * 100))
                    : (3 / BAND) * 100;
                  return (
                    <i
                      key={d.key}
                      /* `relative` and `overflow-hidden` are what the break mark needs: the two
                         notches are absolutely placed and bleed 3px past both edges, and the bar
                         clips them back to its own width. Her markup carries both on every bar. */
                      className="relative min-w-0 max-w-[12px] flex-1 overflow-hidden rounded-[2px]"
                      style={{
                        height: `${pct.toFixed(2)}%`,
                        background: isPeak ? BAR_PEAK : BAR,
                        boxShadow: isPeak ? undefined : BAR_HAIR,
                      }}
                      /* No `title`: her cell is `{bestaat:false, "een meter is geen besturing"}`, and a
                        native tooltip is the browser announcing a control where there is none.
                        The value is already in the accessible name of the strip. */
                    >
                      {/* THE BREAK MARK — two 3px notches in the card's own colour, skewed 11
                        degrees, at 12 and 19 from the top of the bar. Her sizes exactly. A bar cut
                        short with no mark on it is a lie without a confession, which is also why
                        this is drawn only on the bar that was actually cut. */}
                      {draw.breaks && isPeak && (
                        <>
                          <i
                            aria-hidden
                            className="absolute -left-[3px] -right-[3px] top-[12px] h-[3px] bg-bg-surface"
                            style={{ transform: "skewY(-11deg)" }}
                          />
                          <i
                            aria-hidden
                            className="absolute -left-[3px] -right-[3px] top-[19px] h-[3px] bg-bg-surface"
                            style={{ transform: "skewY(-11deg)" }}
                          />
                        </>
                      )}
                    </i>
                  );
                })}
              </div>
              <div className="relative flex items-baseline justify-between text-[10.5px] leading-[normal] text-text-muted">
                <span>{bars[0] ? dayMonth.format(bars[0].date) : ""}</span>
                {/* THE DRAWING NO LONGER DROPS ANYTHING, so there is no truncation left to
                  confess — the axis dates are the period's own ends. What DOES need saying is
                  that a bar has stopped being a day: without it, "peak € 1.425 on Saturday" sits
                  above a row of weeks and reads as if one of those bars were that Saturday. */}
                {bucketSpan > 1 && (
                  <span className="text-text-muted">
                    {t("spendPulse.barSpan", { days: bucketSpan })}
                  </span>
                )}
                {todayPct !== null && (
                  <span
                    className="absolute -translate-x-1/2 whitespace-nowrap text-text-secondary"
                    style={{ left: `${todayPct.toFixed(1)}%` }}
                  >
                    {t("spendPulse.today")}
                  </span>
                )}
                <span>{bars.length ? dayMonth.format(bars[bars.length - 1]!.date) : ""}</span>
              </div>
            </div>

            {/* R17: DETAIL — the weekday histogram. It is the second sentence, and a precise one:
              not WHEN in this period, but WHICH DAY is always expensive. The strip above already
              answers the card's question; this answers the one you ask next. */}
            {stats.maxAvg > 0 && stats.cycleTurned && (
              <CardDetail className="flex items-end gap-[14px]">
                <div className="flex flex-1 items-end gap-[4px]" style={{ height: 24 }}>
                  {stats.avg.map((v, k) => (
                    <span key={k} className="flex flex-1 flex-col items-center gap-[3px]">
                      {/* A weekday holding a withheld day has no average: no bar (#1708). */}
                      {v !== null && (
                        <i
                          className="w-full max-w-[14px] rounded-[2px]"
                          style={{
                            height: Math.max(3, Math.round((v / stats.maxAvg) * 11)),
                            background: k === stats.busiest ? BAR_PEAK : BAR,
                            boxShadow: k === stats.busiest ? undefined : BAR_HAIR,
                          }}
                        />
                      )}
                      <span
                        className={cn(
                          "text-[9px] leading-[normal]",
                          k === stats.busiest ? "text-text-secondary" : "text-text-muted",
                        )}
                      >
                        {WEEKDAYS[k]}
                      </span>
                    </span>
                  ))}
                </div>
                <span className="whitespace-nowrap pb-[2px] text-[10.5px] leading-[normal] text-text-muted">
                  {t("spendPulse.perWeekday")}
                </span>
              </CardDetail>
            )}

            {/* `leading-[normal]` on every small label in this card, measured against her ijkpunt.
              Tailwind preflight sets `html { line-height: 1.5 }` and an arbitrary `text-[Npx]`
              ships no leading of its own, so each of these labels inherited 1.5 where her file
              leaves `normal` (~1.22 on Instrument Sans). Four labels, and the card stood 7px
              taller than her drawing for that alone. The name collision that hides it: CSS
              `normal` is NOT Tailwind's `leading-normal`, which is 1.5 — the arbitrary
              `leading-[normal]` is the one that means what she wrote. */}
            {/* R17: DETAIL — a footer, a chevron and a panel behind it, which is three of the four
              things her test throws out in one block. "Saturday is your heaviest day" is the
              sentence after the answer, not the answer, and a button that opens exactly what rest
              just closed is noise. The trigger carries the marker; the drawer itself is a sibling
              of the card body (see below), because pattern C hangs it off the card and not off
              the row that opened it. */}
            {busiestName && (
              <CardDetail className="-mt-[6px]">
                {/* Same rule: no weekday rows behind it, no chevron and no button. */}
                <CardDrawerTrigger
                  controls={statsId}
                  open={statsOpen}
                  onToggle={toggleStats}
                  empty={stats.weeks.length === 0}
                >
                  {t("spendPulse.busiestDay")}:{" "}
                  <span className="text-text-primary">{busiestName}</span>
                  {` · ${t("common.avgShort")} `}
                  <span className="num tabular text-text-secondary">
                    {formatEur(stats.maxAvg, "row")}
                  </span>
                </CardDrawerTrigger>
              </CardDetail>
            )}
          </div>
        )}
      </div>

      {/* PATTERN C: the drawer hangs off the card's bottom edge — same ground, same hairline, no
        top border, and the card gives up its bottom corners while it is open. */}
      <CardDrawer id={statsId} open={statsOpen} label={t("spendPulse.perWeek")}>
        {/* R28: the ground decides the size. A drawer label is 9px (.label-group), a card head is
          10.5px (.label-micro) — see globals.css. This one was the last drawer on the wrong one. */}
        <p className="label-group">{t("spendPulse.perWeek")}</p>
        <div className="flex flex-col gap-[7px]">
          {stats.weeks.map((w, i) => {
            const top = Math.max(...stats.weeks.map((x) => x.total ?? 0), 1);
            return (
              <div key={i} className="flex items-center gap-[10px]">
                {/* 11.5, not 11 — G3. */}
                <span className="w-[30px] flex-none text-[11.5px] leading-[normal] text-text-muted">
                  {w.label}
                </span>
                <span className="h-[6px] flex-1 overflow-hidden rounded-[3px] bg-bg-elevated">
                  {/* A withheld week keeps the empty track that means "no data" (#1708). */}
                  {w.total !== null && (
                    <i
                      className="block h-full rounded-[3px]"
                      style={{
                        /* A floor, not a rounding: a week with nothing spent — or an amount that
                          rounds to 0% — drew an empty track, indistinguishable from "no data". The
                          day strip beside it already solved this with a deliberate stub for an
                          elapsed zero day; the week list had no floor at all. Her correction, and
                          it belongs on the fill rather than in the percentage. */
                        minWidth: 2,
                        width: `${Math.round((w.total / top) * 100)}%`,
                        background: w.total === top ? BAR_PEAK : "rgb(var(--h4))",
                      }}
                    />
                  )}
                </span>
                {/* WHY the bar is short. The week the period starts or ends in the middle of holds
                  fewer days than the ones beside it, and nothing else in the row says so — a
                  running month's last bar drops to a third and reads as a week of restraint. */}
                {w.days < 7 && (
                  <span className="flex-none text-[10.5px] leading-[normal] text-text-muted">
                    {t("spendPulse.weekPartial", { count: w.days })}
                  </span>
                )}
                {/* 13, not 12.5 — G3, the weekday amounts. Seven 12.5s in her drawing look like a rule
                  and are one habit copied seven times; the ladder has eight rungs. */}
                <span className="num tabular w-[56px] flex-none text-right text-[13px] leading-[normal] text-text-primary">
                  {formatEur(w.total, "row")}
                </span>
              </div>
            );
          })}
        </div>
        {/* The lever. Her drawer footer measure, taken from the Geldstroom drawer directly above
          this card on her board — hairline, 9px, the sentence in muted ink and the amount on the
          right — carrying the line the weekly bars cannot: which day the money would come out of.
          Drawn only above a whole unit of currency, because "row" prints no decimals and a
          40-cent gap would read "€ 0" and claim nothing. A display floor, not rounding. */}
        {busiestName && stats.busiestExcess >= 1 && (
          <div className="flex items-baseline justify-between gap-[10px] border-t border-border-soft pt-[9px] text-[11.5px] text-text-muted">
            <span className="text-pretty">
              {t("spendPulse.busiestExcess", { day: busiestName })}
            </span>
            <span className="num tabular flex-none text-[13px] text-text-primary">
              {formatEur(stats.busiestExcess, "row")}
            </span>
          </div>
        )}
      </CardDrawer>
    </section>
  );
});

/** ISO week number (Mon = start), for the drawer's week labels. */
function isoWeekNumber(d: Date): number {
  const date = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const dayNum = date.getUTCDay() || 7;
  date.setUTCDate(date.getUTCDate() + 4 - dayNum);
  const yearStart = new Date(Date.UTC(date.getUTCFullYear(), 0, 1));
  return Math.ceil(((date.getTime() - yearStart.getTime()) / 86400000 + 1) / 7);
}
