"use client";

import { memo, useMemo } from "react";
import { ComposedChart, Area, Line, XAxis, YAxis, Tooltip, ResponsiveContainer } from "recharts";
import { TrendingUp } from "lucide-react";
import { useCashflow, useFirstWholeMonth } from "@/hooks/use-api";
import { useInViewOnce } from "@/hooks/use-in-view";
import {
  cn,
  formatDate,
  formatEur,
  formatPercent,
  lastWholeMonths,
  monthLabel,
  parseIsoDate,
  withTimeGaps,
} from "@/lib/utils";
import { installationToday } from "@/lib/dates";
import { useT } from "@/lib/i18n/context";
import { getBaseCurrency } from "@/lib/installation-region";
import { isWholeMonth } from "@/lib/ledger-bounds";
import { amountOf, divideMinor, minorOf, subMinor, sumMinor } from "@/lib/money";
import { CardAnswer, CardTile } from "@/components/ui/card-header";
import { CardDetail } from "@/components/ui/card-detail";
import { ErrorState } from "./error-state";
import { CardEmpty, CardSkeleton, CardStale } from "./card-states";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { useChartColors } from "@/hooks/use-chart-colors";
import { useChartScrubber } from "@/hooks/use-chart-scrubber";
import { useRestMode } from "@/hooks/use-rest-mode";
import { BoardCardMenu } from "@/components/ui/card-menu";

type TooltipEntry = { name: string; value: number; color: string };
type TooltipProps = {
  active?: boolean;
  payload?: TooltipEntry[];
  label?: string;
};

// Pill tooltip: each series = its own dark card with colored left border
function ChartTooltip({ active, payload }: TooltipProps) {
  if (!active || !payload?.length) return null;
  // income first, then expenses
  const order = ["income", "expenses"];
  const sorted = order
    .map((name) => payload.find((p) => p.name === name))
    .filter((p): p is TooltipEntry => p != null && p.value > 0);

  return (
    <div className="flex flex-col gap-1 pointer-events-none">
      {sorted.map((p) => (
        <div
          key={p.name}
          className="flex items-center gap-2 rounded-lg border border-border px-3 py-1.5 shadow-lg"
          style={{
            background: "rgb(var(--c-bg-surface))",
            borderLeft: `3px solid ${p.color}`,
          }}
        >
          <span
            className="text-sm font-bold tabular-nums tracking-tight"
            style={{ color: p.color }}
          >
            {/* Both series carry positive magnitudes, so the sign comes from the
                series, not the value. Colour alone cannot carry it: income and
                expense are ΔE 1.8 apart under protanopia (ADR-0017). */}
            {p.name === "expenses" ? "−" : "+"}
            {formatEur(Math.abs(p.value), "row")}
          </span>
        </div>
      ))}
    </div>
  );
}

export const IncomeExpenseTrend = memo(function IncomeExpenseTrend({
  period,
}: {
  /**
   * READ FOR ONE THING ONLY: which month to mark on the axis.
   *
   * This card does NOT follow the period and should not — her contract has it on twelve months,
   * and a twelve-point line asked to show one month is a single dot. What was missing is
   * smaller and real: with the header set to March, nothing on the card said where March was.
   * The axis is the card's own ruler, so the ruler names it.
   */
  period?: { from_date?: string; to_date?: string };
}) {
  const t = useT();
  const { C } = useChartColors();
  const { ref: chartRef, inView } = useInViewOnce<HTMLDivElement>();

  // Twelve WHOLE months, through the one definition the board shares. This card had it right
  // and spelled it itself, which is how the two cards that had it wrong had nothing to drift
  // from. `toISOString` also read the window in UTC, so west of Greenwich the first of the month
  // was the last of the one before.
  const filter = useMemo(() => ({ from_date: lastWholeMonths(12) }), []);

  const { data, isLoading, isFetching, isError, refetch, dataUpdatedAt } = useCashflow(filter);
  /* THE FIRST WHOLE MONTH, which is what makes a past month a WHOLE one (#1538): the server's
     answer for the cashflow filter these bars are counted on (#1744). This card set the date range
     of every account against a month itself, so a hand-kept account's older bookings made whole a
     month the bars had seen only part of. */
  const firstWhole = useFirstWholeMonth().data?.cashflow;

  /* THE MONTHS THAT HAVE FIGURES, and separately the series the chart draws. `/dashboard/cashflow`
     builds its buckets from the months that HAVE transactions, so a month with none produces no
     bucket at all — on this owner's data that has never happened (101 consecutive months), which
     is luck rather than a guarantee. `withTimeGaps` puts such a month back on the axis without
     values, so it takes its width and the line breaks over it instead of drawing a slope nobody
     measured. Everything that READS the series works on `measured`. */
  /** Completed calendar months before a per-month figure may be stated. One, because that is
   *  the card's own promise ("the first comparison lands on 1 September") and because one whole
   *  month is the first value at which the denominator contains a month that actually happened. */
  const MIN_WHOLE_MONTHS = 1;
  const measured = useMemo(
    () =>
      (data ?? []).map((p) => ({
        // The raw `YYYY-MM` alongside the label: the label is localised and abbreviated, so it
        // cannot be compared with anything.
        date: p.month,
        month: p.month,
        label: monthLabel(p.month),
        income: p.income,
        expenses: p.expenses,
        net: p.net,
      })),
    [data],
  );
  const chartData = useMemo(() => withTimeGaps(measured, "month"), [measured]);

  const hasData = measured.length > 0;

  /* HER RULE: name the DATE, not the condition. This card compares whole months, so the first
    comparison it can draw lands on the first of the month after the first WHOLE one — a date the
    card can work out on its own, where "as soon as there are two months" leaves the reader
    counting. The ledger's own month is whole only when it began on the 1st, and no comparison
    lands before the running month is over (#1538): a ledger begun on 23 September compares first
    on 1 November, not on 1 October. With no ledger at all the card still names next month's 1st;
    what it should say there is the designer's to decide (#1538, an [ontwerp] line). */
  const firstComparisonDate = useMemo(() => {
    const now = installationToday();
    const next = new Date(now.getFullYear(), now.getMonth() + 1, 1);
    let lands = next;
    if (firstWhole) {
      const start = parseIsoDate(firstWhole);
      const afterWhole = new Date(start.getFullYear(), start.getMonth() + 1, 1);
      if (afterWhole.getTime() > next.getTime()) lands = afterWhole;
    }
    const iso = `${lands.getFullYear()}-${String(lands.getMonth() + 1).padStart(2, "0")}-01`;
    return formatDate(iso, "heading");
  }, [firstWhole]);
  /* `isFetching`, NOT `isLoading`. TanStack holds `isLoading` true only while there is nothing
     yet, so `dimmed` — which is `loading AND has figures` — was a term that could never be true
     on this card: the refresh state her table describes ("bij een VERVERS blijven de oude
     cijfers op 60% opacity") was written here, wired here, and unreachable here. A refresh
     redrew the card at full strength with no sign that anything was happening. */
  const { skeleton, dimmed } = useSkeletonGate(isFetching, hasData);
  const { errored, showStale } = useStaleFallback(isError, hasData);

  /* The chosen month as `YYYY-MM`, or null when the header holds something that is not one
     month (a quarter, a year, a custom range) — a ruler cannot point at four months at once, and
     marking the first of them would be a quiet lie. */
  const chosenMonth = useMemo(() => {
    const from = period?.from_date;
    const to = period?.to_date;
    if (!from || !to) return null;
    return from.slice(0, 7) === to.slice(0, 7) ? from.slice(0, 7) : null;
  }, [period?.from_date, period?.to_date]);

  const { rest } = useRestMode();
  /* 66 in rest, not 60 — R17's "66px · lijn" class, the same height Prognose and Vermogen
     carry. It had been 60, which is close enough to look deliberate and is why nothing caught
     it: the class is a fixed number precisely so three cards can share one line. */
  const chartHeight = rest ? 66 : 120;
  const { activeIndex, scrubberHandlers } = useChartScrubber();
  // R17: the scrubber is detail — it rewrites the head, which is the one zone rest keeps, with a
  // per-month readout. At rest the head must say what the card says at rest, so the scrub state is
  // not read at all rather than merely dressed over: nothing is left pointing at a month whose
  // figures are no longer on screen. `activeIndex` clears itself on the next pointer leave.
  /* Read from the DRAWN series, because that is what recharts indexes into. Landing on a month
     with no figures gives an entry with no values, and the guard below turns that into the
     resting state rather than into "€ 0 in, € 0 out" — which would be the invented point again,
     in the reading line this time. */
  const hovered = !rest && activeIndex != null ? chartData[activeIndex] : null;
  const active = hovered?.income != null ? hovered : null;

  // No early return on the error: it used to replace the whole card with a bare line of text, so a
  // failed refresh dropped the head — icon, title and period — out of the grid and the cards below
  // it moved up. The head renders in every state; only the body below it changes.

  // The average is over the months that HAVE figures — a month the endpoint never returned is not
  // a zero, it is an absence, and dividing by it would understate every average on the card.
  /* THE RUNNING MONTH IS NOT A MONTH — measured on a fresh install, 30 August 2026 (#750).
   *
   * `measured` is built from `/dashboard/cashflow`, which buckets by calendar month and therefore
   * hands back the CURRENT, unfinished month as a bucket like any other. Divided by
   * `measured.length` that made three days of August one whole month in the denominator, and the
   * card said "-82 per month over 1 month, you kept -109%".
   *
   * Rendered against a rising ledger the arithmetic is visible: with 1, 2 and 3 completed months
   * of history the card said "over 2 / 3 / 4 months" — always one more than there were, always
   * the running month counted whole. So the fix is not a floor on top of the old denominator, it
   * is the denominator: a card that says "per month" divides by months that HAPPENED.
   *
   * The floor then follows from the card's own promise ("This card compares a whole month. The
   * first comparison lands on 1 September"): below one completed month there is no per-month
   * figure to state, and the answer takes the em-dash — the house mark for never measured, not a
   * zero. THE SUM STAYS: the chart keeps every bucket including the running month, because those
   * are sums of what happened. Only the average and the savings rate wait. */
  const thisMonth = useMemo(() => {
    const now = installationToday();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  }, []);
  /* AND PAST IS NOT WHOLE (#1538). A ledger begun on 23 September hands back September as a
     bucket of eight days, and on 1 October this card would divide by it as a month ("per month,
     across 1 month", read off the code in the re-measurement) from eight days. A month counts only when the ledger already existed on
     its first day, and the server says which month that is (`isWholeMonth`, #1744). Until it has
     answered, no month counts. */
  const whole = useMemo(
    () =>
      measured.filter(
        (p) =>
          typeof p.month === "string" && p.month < thisMonth && isWholeMonth(firstWhole, p.month),
      ),
    [measured, thisMonth, firstWhole],
  );
  const count = whole.length;
  const enoughMonths = count >= MIN_WHOLE_MONTHS;
  /* A MONTH THAT WAS RETURNED AND COULD NOT BE CONVERTED is a hole too: `s + null` is `s + 0` in
     JavaScript, so such a month entered the sum as zero while still counting in the divisor — an
     average pulled down twice over, by a month nobody measured. An average is a sum, and a sum with
     a hole is a hole. Asked of the months the average divides only (#2120): a running month or a
     part month without a figure is none of them, and withheld the average it never read. */
  const complete = whole.every((p) => Number.isFinite(p.income) && Number.isFinite(p.expenses));
  /* IN WHOLE MINOR UNITS, DIVIDED ONCE (#1999): a float average of 100.00 and 100.99 is the double
     100.49499…, which printed €100 where the server's one rule (a half away from zero) gives 100.50
     and €101. The net is the two averages' difference, which never rounds. */
  const base = data?.[0]?.base_currency ?? getBaseCurrency();
  const average = (pick: (p: (typeof whole)[number]) => number | null) => {
    const total = sumMinor(
      whole.map((p) => minorOf(pick(p), base)),
      base,
    );
    return complete && enoughMonths && total !== null ? divideMinor(total, count) : null;
  };
  const income = average((p) => p.income);
  const expenses = average((p) => p.expenses);
  const avgIncome = income === null ? null : amountOf(income);
  const avgExpenses = expenses === null ? null : amountOf(expenses);
  const avgNet = income === null || expenses === null ? null : amountOf(subMinor(income, expenses));

  return (
    <div
      // Her card stacks head, answer, legend, chart and axis on her one gap (--cg, 17px).
      className="card flex flex-col gap-[17px]"
    >
      {/* Head. Hand-rolled rather than CardHeader because the scrubber rewrites both lines: on
        hover the title becomes the month and the subtitle its two figures. Her measures
        otherwise — 27px tile, 10px gap, serif 17, an 11px qualifier 2px under it — and NO
        affordance on the right. */}
      <div className="flex items-center gap-[10px]">
        {/* The shared tile, which is also the grip — this head is its own because the scrubber
          rewrites both of its lines, and drawing its own tile cost it the drag handle. */}
        <CardTile icon={TrendingUp} />
        <div>
          <p className="font-serif text-[17px] leading-[1.2] text-text-primary [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]">
            {active ? active.label : t("incomeTrend.title")}
          </p>
          {/* The scrub readout takes the SAME metrics as the qualifier it replaces. At 12px with
            a different leading the head grew by a pixel or two on hover, which on a chart is
            never just cosmetic — see the answer block below. */}
          {active ? (
            /* 14px, STATED, and the same number the resting line below takes. `leading-[normal]`
              is not one value here: this line is the serif numeral face and the one it replaces is
              the sans, and their `normal` differ. Measured: the head was 36.39 at rest and 33.39
              while scrubbing, so the card shrank 3px the moment you touched the chart and grew
              back when you left it — the comment beside this line had warned of exactly that and
              the fix had never been made. */
            <p className="num text-[11.5px] leading-[14px] mt-[2px] tabular-nums">
              <span className="text-income font-semibold">{formatEur(active.income, "row")}</span>
              <span className="text-text-subtle mx-1">·</span>
              <span className="text-expense font-semibold">
                {formatEur(active.expenses, "row")}
              </span>
            </p>
          ) : (
            /* R17: DETAIL, like every other subtitle. And the window it states is no longer
              lost with it — that was the defect she found in her OWN board (v4.8): this card
              does not follow the period picker, its period lived only here, and a subtitle
              leaves in Zen. So the resting state showed a twelve-month average with no period at
              all, which is the silent untruth R18 exists against. The reading line now carries
              "over 12 maanden" in its FIRST clause, where R18b can never drop it. */
            <CardDetail className="text-[11.5px] text-text-muted leading-[14px] mt-[2px]">
              {t("incomeTrend.period")}
            </CardDetail>
          )}
        </div>
        <span className="flex-1" />
        {/* No control of its own (the scrubber lives on the chart), so the right-hand row is
          the menu alone — and every card has one. */}
        <div className="h-[24px] w-[24px] flex-none">
          <BoardCardMenu />
        </div>
      </div>

      {/* The body, in four states — the head above is identical in all of them, so the card never
        jumps when the data lands. */}
      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {errored ? (
        /* ── Error ── one line for what failed and one for when it last worked; `dataUpdatedAt` is
          the query's own record, so nothing had to be stored to say it. */
        <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
      ) : skeleton ? (
        /* ── Loading ── the answer bar, its reading line and two rows: bars on the real measures,
          not a 120px grey plate where the chart will be. */
        <CardSkeleton />
      ) : hasData ? (
        /* One flex item carries the refresh dim, repeating the card's own 17px gap so the answer,
          the legend, the plot and the month strip stay exactly where they were. */
        <div
          className={cn(
            "flex flex-col gap-[17px]",
            dimmed && "opacity-60 transition-opacity duration-[var(--t-vinger)]",
          )}
        >
          {/* The card's answer: the average NET per month, with the two averages it is made of as
        its reading. Those three used to sit in a footer under the chart as equal-weight stats,
        which made the card arrive at its point last — and until now the footer was still there
        as well, so the card stated the same three figures twice. Her card has no footer.

        It stays put while you scrub. It used to be hidden on hover, and that made the card
        UNUSABLE rather than merely restless: dropping it took 67px out of a 342px card, which
        lifted the chart out from under the cursor, which cleared the hover, which put the block
        back and dropped the chart onto the cursor again — a loop that ran at frame rate. A
        chart may never resize its own card in response to being pointed at. */}
          <CardAnswer
            value={formatEur(avgNet, "sum", undefined, true)}
            /* A withheld average has no direction — `null >= 0` is TRUE, so the bare test
              would have tinted the dash green. */
            tone={avgNet == null ? undefined : avgNet >= 0 ? "income" : "expense"}
            /* A4, her ruling: the ANSWER stays the average net — that is a measurement, where a
              coverage percentage is an interpretation of two measurements and would be the only
              percentage in an answer position on the whole board. The 63% keeps its place one
              line down. The two averages come out entirely: they are already in the legend
              directly beneath this line, and saying them twice is what made the line long. */
            /* AN ARRAY, not a string — that is the whole of R18 on this card. CardAnswer only
              runs the clause budget when `note` is a clause list; a single interpolated string
              with the "·" already baked in falls through to the raw render, so a narrow column
              WRAPPED the line instead of dropping "je hield N% over" whole. The mechanism was
              already here and this card was not using it. */
            note={[
              /* THE CLAUSE WAITS WITH THE FIGURE IT DESCRIBES. With no completed month, or one
                withheld (#2150), the answer is the em-dash, and "per month over 0 months" under it
                is a denominator announcing that it has nothing in it — measured on the fresh
                instance before this line existed. A withheld figure takes no caption. */
              ...(avgNet == null
                ? []
                : [
                    /* SAYS THE COUNT IT DIVIDED BY. The averages above are over `count` months — what
                the range actually returned — and the sentence beside them said twelve regardless.
                A reader who opened the card on a three-month range read a three-month average
                labelled as a year. And the percentage goes through the formatter: hand-rolled it
                printed an ASCII hyphen for a negative month and an English decimal point beside
                amounts written with a comma. */
                    t("incomeTrend.answerPeriod", { count }),
                  ]),
              /* "You kept N%" is a reading that asserts a comparison, so it goes entirely when
                either side is missing rather than being stated about a dash. */
              ...(avgIncome != null && avgExpenses != null && avgIncome > 0
                ? [
                    t("incomeTrend.answerKept", {
                      pct: formatPercent(((avgIncome - avgExpenses) / avgIncome) * 100),
                    }),
                  ]
                : []),
            ]}
          />

          {/* Legend — her 6px dots, 11px labels, 14px apart. */}
          {/* R17: DETAIL. This legend names the two series; the reading line already says which is
        which ("{income} in, {expenses} out") and the two lines keep their inks, so at rest the
        shape does not rest ON it — unlike the month strip under the plot, which is an axis and
        stays. The block itself carries the marker, never a wrapper around it: a wrapper takes its
        child's place in the flex column and the 17px card gaps stop landing where they did. */}
          <CardDetail className="flex items-center gap-[14px] text-[11.5px] text-text-muted">
            <span className="flex items-center gap-[5px]">
              <span className="w-[6px] h-[6px] rounded-full flex-shrink-0 bg-income" />
              {t("incomeTrend.income")}
            </span>
            <span className="flex items-center gap-[5px]">
              <span className="w-[6px] h-[6px] rounded-full flex-shrink-0 bg-expense" />
              {t("incomeTrend.expenses")}
            </span>
          </CardDetail>

          {/* R17's shape class "66px · lijn", at the bottom — see globals.css for the token
            grammar. THE MARKER IS ON THE GROUP, not on the plot: the month axis under it is part
            of the shape and stays in rest ("een aslabel bij een grafiek is geen detail"), so with
            the marker on the plot alone the shape measured 41px from the card's bottom instead of
            17 — the axis was sitting in the gap the rule is about.
            AND IT KEEPS THE PARENT'S 17px GAP. The chart and its axis used to be siblings in the
            card's own `gap-[17px]` column, and the axis's `-mt-[4px]` is tuned against exactly
            that — 17 less 4 is the 13px she draws under the plot. Wrapping them with no gap made
            the negative margin the whole distance, so the months rode 4px UP into the chart, in
            both states. A wrapper that changes the spacing it inherits is not a wrapper. */}
          <div className="flex flex-col gap-[17px]" data-vorm="lijn onder">
            {/* Chart */}
            <div
              role="img"
              aria-label={t("chart.ariaLabel.incomeExpense")}
              ref={chartRef}
              /* HER ZEN ROW for this card is "antwoord + lijn 60px", and her statentabel states the
              rule for every card at once: "detail valt weg, de VORM blijft op vaste hoogte:
              grafiek 60px, balk 40px, sparkline 30px". The shape stays because a card with only
              a figure left has lost what makes it a chart card; it halves because the detail it
              carried — the scrubbable months, the tooltip — is gone. Done here rather than in
              the stylesheet: the two cards that already clamp do it through an id, and this card
              has none. */
              style={{ minHeight: chartHeight }}
            >
              {inView && (
                <ResponsiveContainer width="100%" height={chartHeight}>
                  <ComposedChart
                    data={chartData}
                    margin={{ top: 8, right: 0, left: 0, bottom: 0 }}
                    {...scrubberHandlers}
                  >
                    {/* Her axis is not IN the plot: the svg is 120px of chart and the months sit
                  under it as their own row. Left inside, recharts would spend part of those
                  120px on tick labels and the trend would be shorter than hers by the height
                  of the type. */}
                    {/* A TIME AXIS. Keyed on the label it was a category axis: a month the
                  endpoint never returned took zero width, so twelve months with one missing
                  were drawn as wide as eleven consecutive ones. */}
                    <XAxis
                      dataKey="ts"
                      type="number"
                      scale="time"
                      domain={["dataMin", "dataMax"]}
                      hide
                    />
                    <YAxis hide domain={["auto", "auto"]} />

                    <Tooltip
                      content={<ChartTooltip />}
                      cursor={{
                        stroke: C.muted,
                        strokeWidth: 1,
                        strokeDasharray: "4 3",
                        strokeOpacity: 0.5,
                      }}
                    />

                    {/* Income — a 1.6 line in the income ink over ONE flat wash. The wash is the
                  ACCENT, not the income green: her chart lets the line carry the polarity and
                  keeps the area neutral, so the two series read as one picture. */}
                    <Area
                      dataKey="income"
                      stroke={C.income}
                      strokeWidth={1.6}
                      fill={C.accent}
                      fillOpacity={0.08}
                      type="monotone"
                      dot={false}
                      activeDot={{ r: 4, fill: C.income, stroke: C.surface, strokeWidth: 2 }}
                      name="income"
                    />

                    {/* Expenses — her dashed 1.3 at 85%, no fill. */}
                    <Line
                      dataKey="expenses"
                      stroke={C.expense}
                      strokeOpacity={0.85}
                      strokeWidth={1.3}
                      strokeDasharray="3 3"
                      dot={false}
                      activeDot={{ r: 4, fill: C.expense, stroke: C.surface, strokeWidth: 2 }}
                      type="monotone"
                      name="expenses"
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              )}
            </div>

            {/* The months, as her own row under the plot: 10px, muted, spread edge to edge. The -4px
            pulls it to her 13px under the chart while the card keeps one gap. */}
            {/* R17: this STAYS. It is the x-axis, drawn outside the svg — a line with no months under
            it is a picture of a slope, not twelve of them. An axis under a shape is not detail. */}
            <div
              aria-hidden
              className="-mt-[4px] flex justify-between text-[10.5px] leading-none text-text-muted"
            >
              {/* The MEASURED months, not the padded series: a month the endpoint never returned has
              no label to print, and a blank between two names reads as a mistake rather than as
              an absence. The gap is said by the line, once. */}
              {measured.map((p, i) => (
                // TWO MARKS, and they say different things. The month you are IN takes one step
                // darker — twelve labels in one ink is a ruler, and her axis says which end of it
                // is now. The month the HEADER is set to takes the full ink and the weight, because
                // that is the one the reader asked for; if they are the same month, the stronger
                // mark wins and the row still carries exactly one.
                <span
                  key={p.label}
                  className={cn(
                    chosenMonth && p.month.slice(0, 7) === chosenMonth
                      ? "font-semibold text-text-primary"
                      : i === chartData.length - 1
                        ? "text-text-secondary"
                        : undefined,
                  )}
                >
                  {p.label}
                </span>
              ))}
            </div>
          </div>
        </div>
      ) : isLoading ? null : (
        /* ── Empty ── one muted line naming the mechanism, where a 28px icon and "No transaction
          data yet." used to sit in a 120px box. Nothing here can be hurried from this card — the
          months fill as transactions arrive — so there is no action and the card just gets
          shorter. */
        <CardEmpty>{t("incomeTrend.emptyMechanism", { date: firstComparisonDate })}</CardEmpty>
      )}
    </div>
  );
});
