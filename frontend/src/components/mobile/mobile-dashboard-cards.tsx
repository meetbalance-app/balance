"use client";

import { useMemo, useState } from "react";
import {
  ArrowLeftRight,
  Activity,
  TrendingUp,
  Repeat,
  LineChart,
  Grid3x3,
  Landmark,
  Coins,
  CalendarClock,
} from "lucide-react";
import {
  useCategoryBreakdownFull,
  useCategoryName,
  useDashboardSummary,
  useDailySpend,
  useIncomeSources,
  useRecurringExpenses,
  useCashflow,
  useForecast,
  useMultiCategoryTrend,
  useNetWorthHistory,
  useInvestments,
  useInvestmentSummary,
  useCurrencyExposure,
  useFirstWholeMonth,
} from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";
import { installationToday } from "@/lib/dates";
import { isWholeMonth } from "@/lib/ledger-bounds";
import { byAmountThenId } from "@/lib/rank";
import { recurringTab } from "@/lib/recurring-tab";
import { displayCategoryName } from "@/lib/category-name";
import { heatFor } from "@/lib/colors";
import { useChartColors } from "@/hooks/use-chart-colors";
import {
  NOT_MEASURED,
  formatEur,
  lastWholeMonths,
  measuredExtent,
  measuredInk,
  parseIsoDate,
} from "@/lib/utils";
import {
  STRIP_DAYS,
  buildWindow,
  coveredDays,
  perElapsedDay,
  resolveBounds,
} from "@/components/dashboard/spend-pulse-window";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import type { ResolvedPeriod } from "@/components/mobile/mobile-period-picker";
import type { LucideIcon } from "lucide-react";
import {
  Card,
  Amount,
  Pill,
  Bar,
  SectionHeader,
  THUMB_HEIGHT,
  TILES,
} from "@/components/mobile/mobile-ui";
import { ErrorState } from "@/components/dashboard/error-state";
import { normalizeIncomeSources } from "@/components/dashboard/income-sources";
import { readList, readRecord } from "@/components/mobile/answer-shape";

type P = { period: ResolvedPeriod };
const periodFilter = (p: ResolvedPeriod) => ({ from_date: p.from_date, to_date: p.to_date });

/**
 * A phone card with nothing in it yet — her D9, and the reason it exists is that ten cards used
 * to answer that case with `return null`.
 *
 * A card that removes itself when its data is missing gives a half-synced phone a shorter list
 * and no explanation: the reader cannot tell an absent card from a card that was never there.
 * She reserves self-hiding for exactly TWO — Valutarisico and Beleggingen — because those are
 * about something you can *not have*, and a currency card with no foreign currency is noise
 * rather than an empty state. Every other card is about money everyone has.
 *
 * The line says the MECHANISM, never the absence — the same rule the desktop `CardEmpty`
 * follows. No figure, no illustration, no exclamation mark: a zero in 30px would read as a
 * measurement, and this is the absence of one.
 */
function MobileCardEmpty({
  icon,
  title,
  line,
}: {
  icon: LucideIcon;
  title: React.ReactNode;
  line: string;
}) {
  return (
    <Card className="p-5">
      <SectionHeader icon={icon} title={title} />
      <p className="mt-3 text-[13px] leading-[1.55] text-text-muted">{line}</p>
    </Card>
  );
}

/**
 * A phone card whose read failed, or answered in a shape the card cannot read (#1788): the
 * desktop cards' `ErrorState` in the phone card's frame. Without it a failed read drew the
 * first-run line above — "appears once ..." about data that was there and did not arrive — and
 * the two self-hiding cards left the page as if there were nothing to show.
 */
function MobileCardError({
  icon,
  title,
  onRetry,
}: {
  icon: LucideIcon;
  title: React.ReactNode;
  onRetry: () => void;
}) {
  return (
    <Card className="p-5">
      <SectionHeader icon={icon} title={title} />
      <ErrorState className="mt-3" onRetry={onRetry} />
    </Card>
  );
}

/* ───────────────────────── Money flow (waterfall) ───────────────────────── */
export function MoneyFlowCard({ period }: P) {
  const t = useT();
  const catName = useCategoryName();
  const sumQuery = useDashboardSummary(periodFilter(period));
  // The whole answer, totals included: the slices alone cannot say what no category holds.
  // The same query key as the slices-only hook, so this costs no request.
  const catsQuery = useCategoryBreakdownFull(periodFilter(period));
  const { value: sum, failed: sumFailed } = readRecord(sumQuery);
  const { value: catsAnswer, failed: catsAnswerFailed } = readRecord(catsQuery);
  const { rows: catsData, failed: catsRowsFailed } = readList(catsQuery, (c) => c.items);
  const catsFailed = catsAnswerFailed || catsRowsFailed;
  // Withheld is not zero — the card's own empty state below is the honest answer.
  const income = sum?.total_income_month ?? null;
  /* THE LINES ADD UP TO THE NET (#1685), by the desktop waterfall's rule. The card drew the six
     largest categories and nothing else, so spending with no category and every category past the
     sixth were in the net and on no line: "Income € 75" was followed straight by "Net −€ 82".
     Uncategorized joins the posts as an ordinary post (`cashflow-waterfall.tsx`: it folds like
     one), and the posts past the sixth fold into one "Other categories" line, drawn last as the
     Reports donut draws its rest. */
  const uncategorizedTotal = catsAnswer?.uncategorized_total ?? null;
  const top = useMemo(() => {
    const posts = catsData
      .filter((c) => (c.total ?? 0) > 0 && c.category_id !== "cat_uncategorized")
      // A subcategory is drawn under its own name, as on the desktop waterfall (#1582): an
      // item carries its OWN spend, so dropping the children dropped their money off the card.
      .map((c) => ({
        key: c.category_id,
        label: displayCategoryName(catName(c.category_id, c.category_name), t),
        amount: c.total ?? 0,
      }));
    /* ONE UNCATEGORIZED LINE, AND IT IS THE REMAINDER (#2011): `uncategorized_total` holds the
       spending with no category AND the row filed under Uncategorized, so that row is drawn
       through it. */
    if (uncategorizedTotal != null && uncategorizedTotal > 0.005)
      posts.push({
        key: "cat_uncategorized",
        label: t("categoryNames.cat_uncategorized"),
        amount: uncategorizedTotal,
      });
    // Six are drawn; a tie must not decide which six (#514).
    posts.sort(
      byAmountThenId(
        (p) => p.amount,
        (p) => p.key,
      ),
    );
    const rest =
      sumAmounts(
        posts.slice(6).map((p) => p.amount),
        getBaseCurrency(),
      ) ?? Number.NaN;
    const shown = posts.slice(0, 6);
    if (rest > 0)
      shown.push({ key: "__rest", label: t("moneyFlow.otherCategories"), amount: rest });
    return shown;
  }, [catsData, uncategorizedTotal, catName, t]);
  // The breakdown's own total, which the lines above add up to — the desktop waterfall's
  // `totalExpense`. Null when it or a line is withheld, and the card then takes its empty state.
  const expenses =
    uncategorizedTotal === null || catsData.some((c) => c.total === null)
      ? null
      : (catsAnswer?.total_spend ?? null);
  if (sumFailed || catsFailed)
    return (
      <MobileCardError
        icon={ArrowLeftRight}
        title={t("mobile.moneyFlowTitle")}
        onRetry={() => {
          void sumQuery.refetch();
          void catsQuery.refetch();
        }}
      />
    );
  if (income == null || expenses == null || (income === 0 && expenses === 0))
    return (
      <MobileCardEmpty
        icon={ArrowLeftRight}
        title={t("mobile.moneyFlowTitle")}
        line={t("mobile.emptyMoneyFlow")}
      />
    );
  // Both are proven present by the early return above, so the whole card below runs on numbers.
  const net = income - expenses;
  const scale = Math.max(income, expenses, 1);
  return (
    <Card className="p-5">
      <SectionHeader
        icon={ArrowLeftRight}
        title={t("mobile.moneyFlowTitle")}
        sub={period.label}
        right={
          <span
            className={`text-[13px] font-semibold tabular ${net < 0 ? "text-expense" : "text-income"}`}
          >
            {net < 0 ? "−" : "+"}
            {formatEur(Math.abs(net), "row")}
          </span>
        }
      />
      <div className="mt-4 flex flex-col gap-2.5">
        <Row
          label={t("mobile.income")}
          value={formatEur(income, "sum")}
          pct={(income / scale) * 100}
          tone="bg-income"
          valueClass="text-income"
        />
        {top.map((p) => (
          <Row
            key={p.key}
            label={p.label}
            value={`−${formatEur(p.amount, "row")}`}
            pct={(p.amount / scale) * 100}
            tone="bg-expense"
            valueClass="text-expense"
          />
        ))}
        <div className="flex items-center justify-between pt-2.5 mt-0.5 border-t border-border-soft">
          <span className="text-[13px] font-bold">{t("mobile.net")}</span>
          <Amount
            className={`text-[13px] font-semibold ${net < 0 ? "text-expense" : "text-income"}`}
          >
            {net < 0 ? "−" : "+"}
            {formatEur(Math.abs(net), "row")}
          </Amount>
        </div>
      </div>
    </Card>
  );
}
function Row({
  label,
  value,
  pct,
  tone,
  valueClass,
}: {
  label: string;
  value: string;
  pct: number;
  tone: string;
  valueClass: string;
}) {
  return (
    <div>
      <div className="flex items-center justify-between mb-1">
        <span className="text-[13px] font-semibold truncate pr-2">{label}</span>
        <Amount className={`text-[11.5px] shrink-0 ${valueClass}`}>{value}</Amount>
      </div>
      {/* r3, not a pill: her radius rule gives 999px only UNDER 5px, and this is 8. The
        same bar on the desktop is 3px, so the phone was rounding a shape the board keeps square. */}
      <div className="h-2 rounded-[3px] bg-bg-elevated overflow-hidden">
        <div
          className={`h-full rounded-full ${tone}`}
          style={{ width: `${Math.min(Math.max(pct, 2), 100)}%` }}
        />
      </div>
    </div>
  );
}

/* ───────────────────────── Spend pulse (heatmap) ───────────────────────── */
export function SpendPulseCard({ period }: P) {
  const t = useT();
  const dailyQuery = useDailySpend(periodFilter(period));
  const { rows: days, failed } = readList(dailyQuery, (daily) => daily.days);
  /* ONE CALCULATOR, second half: the desktop card stops its denominator at the server's first day
     of the cashflow filter these days are counted on (#1975), and a phone showing the same reader
     the same month has to stop at the same day. Shared query key, so this costs no request. */
  const firstDay = useFirstWholeMonth().data?.cashflow_first_day;
  const ledgerStart = useMemo(
    () => (firstDay ? new Date(`${firstDay}T00:00:00`) : null),
    [firstDay],
  );
  const stats = useMemo(() => {
    /* A WITHHELD DAY (#1708) — an amount in a currency with no rate — is null. It adds nothing to
       the colour scale, and the peak is withheld with it, as the average is (`perElapsedDay`). */
    const totals = days.map((d) => d.total).filter((v): v is number => v !== null);
    const max = Math.max(1, ...totals);
    const peak = totals.length < days.length ? null : Math.max(0, ...totals);
    /* ONE CALCULATOR, and this side was the wrong one. It read
         `nonZero = totals.filter(x => x > 0); avg = sum(nonZero) / nonZero.length`
       — the average of the days that carried a charge — under a label that says "per day", while
       the desktop card divided by the days that had ELAPSED and defended that choice in a comment
       this file never saw. Measured 30 August 2026, one account, six transactions over three days
       of a thirty-day month: this card said **€ 52/day** and the desktop said **€ 5/day**, on the
       same data, on the same day, for the same reader.
       `perElapsedDay` is now the only place that division lives. It needs the filled window, not
       the API's rows — the API returns only days that HAVE a charge, so the days you spent nothing
       on have to be put back before they can be counted. */
    const now = installationToday();
    const window = buildWindow(
      days,
      resolveBounds(days, periodFilter(period), now),
      now,
      STRIP_DAYS,
    );
    return { max, avg: perElapsedDay(coveredDays(window.days, ledgerStart)), peak, window };
  }, [days, period, ledgerStart]);
  if (failed)
    return (
      <MobileCardError
        icon={Activity}
        title={t("mobile.spendPulseTitle")}
        onRetry={() => void dailyQuery.refetch()}
      />
    );
  if (days.length === 0)
    return (
      <MobileCardEmpty
        icon={Activity}
        title={t("mobile.spendPulseTitle")}
        line={t("mobile.emptySpendPulse")}
      />
    );
  /* Group into Mon..Sun columns × weeks, over THE FILLED WINDOW, as the desktop card draws it. The
     API's rows hold only the days that carried a charge, and a week closed only on a Sunday among
     them: two Tuesdays with no charged Sunday between them shared one cell, the first drawn over,
     and a Monday after a Wednesday stood in that Wednesday's column. A future day keeps its slot
     and gets no mark ("not happened yet", never "nothing spent"). */
  const cells = stats.window.days.map((d) => ({
    day: d.iso,
    total: d.total,
    future: d.future,
    dow: (d.date.getDay() + 6) % 7, // 0 = Monday
    intensity: (d.total ?? 0) / stats.max,
  }));
  const weeks: ((typeof cells)[number] | null)[][] = [];
  let cur: ((typeof cells)[number] | null)[] = new Array(7).fill(null);
  cells.forEach((c, i) => {
    cur[c.dow] = c;
    if (c.dow === 6 || i === cells.length - 1) {
      weeks.push(cur);
      cur = new Array(7).fill(null);
    }
  });
  const dowLabels = t("mobile.dowShort").split(",");
  return (
    <Card className="p-5">
      <SectionHeader
        icon={Activity}
        title={t("mobile.spendPulseTitle")}
        sub={period.label}
        right={
          <span className="text-[11.5px] text-text-muted">
            {t("mobile.avgPerDay", { amount: formatEur(stats.avg, "row") })}
          </span>
        }
      />
      <div className="mt-4 flex gap-2.5">
        {/* NO TOP PADDING (#1684): the week columns beside it start at the top, with no header
            row. The `pt-[18px]` that stood here put each letter almost a row low, so a Wednesday
            sat beside the "T" of Tuesday. */}
        <div className="flex flex-col gap-1 text-[10.5px] font-semibold text-text-muted">
          {dowLabels.map((d, i) => (
            <div key={i} className="h-[18px] leading-[18px]">
              {d}
            </div>
          ))}
        </div>
        <div className="flex gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {weeks.map((wk, wi) => (
            <div key={wi} className="flex flex-col gap-1">
              {wk.map((c, di) => (
                <div
                  key={di}
                  className="w-[18px] h-[18px] rounded-[4px]"
                  style={{
                    background:
                      c && c.total !== null && c.total > 0
                        ? `color-mix(in srgb, rgb(var(--c-expense)) ${Math.round(20 + c.intensity * 80)}%, rgb(var(--c-bg-elevated)))`
                        : "rgb(var(--c-bg-elevated))",
                  }}
                  title={c && !c.future ? `${c.day}: ${formatEur(c.total, "sum")}` : ""}
                />
              ))}
            </div>
          ))}
        </div>
      </div>
      <div className="mt-3 text-[11.5px] text-text-muted">
        {t("mobile.peakDay", { amount: formatEur(stats.peak, "row") })}
      </div>
    </Card>
  );
}

/* ───────────────────────── Income sources ───────────────────────── */
export function IncomeSourcesCard({ period }: P) {
  const t = useT();
  const sourcesQuery = useIncomeSources(periodFilter(period));
  const { rows: raw, failed } = readList(sourcesQuery);
  /* THE DESKTOP CARD'S ROWS (#2825, MOB-4): the server's names tidied and two spellings of one
     payer merged into one row, by the desktop's own `normalizeIncomeSources`. The phone sliced the
     raw list, so one employer in two spellings was two rows and a processor's prefix was printed. */
  const sources = useMemo(() => normalizeIncomeSources(raw), [raw]);
  // A source with no rate keeps its row and shows the dash; the grand total falls with it,
  // because a total that quietly left one source out is smaller than the truth.
  const top = sources.filter((s) => s.total === null || s.total > 0).slice(0, 6);
  const total = sumAmounts(
    sources.map((x) => x.total),
    getBaseCurrency(),
  );
  if (failed)
    return (
      <MobileCardError
        icon={TrendingUp}
        title={t("mobile.incomeSourcesTitle")}
        onRetry={() => void sourcesQuery.refetch()}
      />
    );
  if (top.length === 0)
    return (
      <MobileCardEmpty
        icon={TrendingUp}
        title={t("mobile.incomeSourcesTitle")}
        line={t("mobile.emptyIncomeSources")}
      />
    );
  return (
    <Card className="p-5">
      <SectionHeader
        icon={TrendingUp}
        title={t("mobile.incomeSourcesTitle")}
        sub={period.label}
        right={
          <span className="text-[13px] font-semibold text-income tabular">
            {formatEur(total, "row")}
          </span>
        }
      />
      <div className="mt-4 flex flex-col gap-3">
        {top.map((s) => (
          <div key={s.name}>
            <div className="flex items-center justify-between mb-1">
              <span className="text-[13px] font-semibold truncate pr-2">{s.name}</span>
              <Amount className="text-[11.5px] text-income shrink-0">
                {formatEur(s.total, "row")}
              </Amount>
            </div>
            <Bar
              pct={total !== null && total > 0 && s.total !== null ? (s.total / total) * 100 : 0}
              tone="income"
            />
          </div>
        ))}
      </div>
    </Card>
  );
}

/* ───────────────────────── Subscriptions & fixed costs ───────────────────────── */
export function SubscriptionsCard() {
  const t = useT();
  const catName = useCategoryName();
  const recurringQuery = useRecurringExpenses();
  const { rows: listed, failed } = readList(recurringQuery);
  /* A bill the reader paused or canceled is no recurring cost any more (#2904): the desktop card's
     month, year and tab totals drop it at once, and so do this card's head, tabs and rows. */
  const recurring = useMemo(() => listed.filter((r) => !r.stopped_by_reader), [listed]);
  const [tab, setTab] = useState<"subscription" | "fixed">("subscription");
  const items = useMemo(
    () =>
      recurring
        // The desktop card's tab rule (#1338): the reader's choice, then the two flags, and a
        // payment with neither is a fixed cost — it used to be on neither tab here.
        .filter(
          (r) =>
            r.is_active && recurringTab(r) === (tab === "subscription" ? "subscriptions" : "fixed"),
        )
        // An unpriceable charge is not a cheap one: it sorts last rather than wherever the
        // subtraction leaves it, and the total falls with it instead of quietly omitting it.
        .sort((a, b) => (b.monthly_equivalent ?? -Infinity) - (a.monthly_equivalent ?? -Infinity)),
    [recurring, tab],
  );
  /* THE HEAD'S FIGURE IS THE TITLE'S: the month's cost of every active recurring payment, the
     subscriptions AND the fixed costs, as the desktop's Recurring card states it (`runningMonthly`).
     It was the open tab's total alone, beside a title naming both, so the default view printed the
     subscriptions as if they were the whole (#2825, MOB-3). The tabs choose the list, not the sum. */
  const total = sumAmounts(
    recurring.filter((r) => r.is_active).map((r) => r.monthly_equivalent),
    getBaseCurrency(),
  );
  // Read on every bill found, stopped ones too: a reader who stopped them all is told the tab is
  // empty, not that nothing was found yet.
  const anySub = listed.some((r) => r.is_active && recurringTab(r) === "subscriptions");
  const anyFixed = listed.some((r) => r.is_active && recurringTab(r) === "fixed");
  if (failed)
    return (
      <MobileCardError
        icon={Repeat}
        title={t("mobile.subsTitle")}
        onRetry={() => void recurringQuery.refetch()}
      />
    );
  if (!anySub && !anyFixed)
    return (
      <MobileCardEmpty
        icon={Repeat}
        title={t("mobile.subsTitle")}
        line={t("mobile.emptySubscriptions")}
      />
    );
  return (
    <Card className="p-5">
      <SectionHeader
        icon={Repeat}
        title={t("mobile.subsTitle")}
        right={
          <span className="text-[13px] font-semibold text-expense tabular">
            {formatEur(total, "row")}
            {t("mobile.perMonthShort")}
          </span>
        }
      />
      <div className="mt-3 inline-flex items-center p-1 rounded-full bg-bg-segment w-full [&>button]:flex-1">
        {(["subscription", "fixed"] as const).map((v) => (
          <button
            key={v}
            type="button"
            onClick={() => setTab(v)}
            className={`h-8 px-4 rounded-full text-[11.5px] font-semibold transition-colors ${THUMB_HEIGHT} ${tab === v ? "bg-text-primary text-bg-base" : "text-text-muted"}`}
          >
            {t(v === "subscription" ? "mobile.subsTabSubs" : "mobile.subsTabFixed")}
          </button>
        ))}
      </div>
      <div className="mt-2">
        {items.length === 0 ? (
          <div className="text-[11.5px] text-text-muted py-4 text-center">
            {t("mobile.subsEmpty")}
          </div>
        ) : (
          items.slice(0, 8).map((r) => (
            <div
              key={`${r.key_kind}:${r.key_value}`}
              className="flex items-center justify-between py-2.5 border-t border-border-soft first:border-t-0"
            >
              <div className="min-w-0 pr-2">
                <div className="font-semibold text-[13px] truncate">{r.label}</div>
                <div className="text-[11.5px] text-text-muted">
                  {r.notice_warning_days != null
                    ? t("mobile.subsNotice", { days: r.notice_warning_days })
                    : catName(r.category_id ?? "", r.category_name ?? "")}
                </div>
              </div>
              <div className="text-right shrink-0">
                <Amount className="block text-[13px] font-medium text-expense">
                  {formatEur(r.monthly_equivalent, "row")}
                  {t("mobile.perMonthShort")}
                </Amount>
                {r.amount_trend != null && Math.abs(r.amount_trend) >= 0.01 && (
                  <span
                    className={`text-[11.5px] font-semibold tabular-nums ${r.amount_trend > 0 ? "text-expense" : "text-income"}`}
                  >
                    {r.amount_trend > 0 ? "▲" : "▼"} {Math.abs(Math.round(r.amount_trend * 100))}%
                  </span>
                )}
              </div>
            </div>
          ))
        )}
      </div>
    </Card>
  );
}

/* ───────────────────────── Income vs expenses trend (12m) ───────────────────────── */
export function IncomeExpenseTrendCard() {
  /* THIRTEEN WHOLE MONTHS UNDER A LABEL THAT SAID TWELVE. The first of THIS month a year back
     to today is August-to-August inclusive — thirteen month names — and the head above it reads
     "Laatste 12 maanden". Through the board's one definition it is twelve, and the label is
     true. Her ruling of 13 August: a span carrying the word MONTHS is made of whole months, and
     two cards that mean the same thing say the same thing. */
  const t = useT();
  const pointsQuery = useCashflow({ from_date: lastWholeMonths(12) });
  const { rows: points, failed } = readList(pointsQuery);
  /* ONE WHOLE OBSERVED MONTH BEFORE A BAR (#1538), the desktop card's `MIN_WHOLE_MONTHS`. The
     floor was an empty answer, and `/dashboard/cashflow` buckets the running month like any
     other: on a ledger three days old this drew one pair of bars under "Last 12 months", three
     days standing where twelve months were promised. A month counts once it has ended AND the
     ledger already existed on its 1st, the server's rule for an observed month, which it names for
     the cashflow filter these bars are counted on (#1744). A month not known yet proves nothing,
     so the card waits. */
  const firstWhole = useFirstWholeMonth().data?.cashflow;
  const thisMonth = lastWholeMonths(1);
  const observed = points.some(
    (p) => `${p.month}-01` < thisMonth && isWholeMonth(firstWhole, p.month),
  );
  if (failed)
    return (
      <MobileCardError
        icon={LineChart}
        title={t("mobile.incomeVsExpensesTitle")}
        onRetry={() => void pointsQuery.refetch()}
      />
    );
  if (!observed)
    return (
      <MobileCardEmpty
        icon={LineChart}
        title={t("mobile.incomeVsExpensesTitle")}
        line={t("mobile.emptyTrend")}
      />
    );
  /* A GAP IS NOT A TROUGH, and here it was worse than that. `height: ${(p.income / max) * 100}%`
     yields `NaN%` for a withheld month, which CSS drops — leaving a bar of ZERO HEIGHT that is
     indistinguishable from a month in which nothing came in. A measured zero and an unmeasured
     month looked identical, and nothing on the card contradicted it. That month now gets no bar
     at all and an em-dash on the axis where its label would be. */
  const max = Math.max(
    1,
    ...points.flatMap((p) =>
      [p.income, p.expenses].filter((v): v is number => v !== null && Number.isFinite(v)),
    ),
  );
  const isMeasured = (m: (typeof points)[number]) =>
    m.income !== null &&
    Number.isFinite(m.income) &&
    m.expenses !== null &&
    Number.isFinite(m.expenses);
  const fmtM = (m: string) =>
    new Intl.DateTimeFormat(getActiveBcp47(), { month: "short" }).format(
      new Date(`${m}-01T00:00:00`),
    );
  return (
    <Card className="p-5">
      <SectionHeader
        icon={LineChart}
        title={t("mobile.incomeVsExpensesTitle")}
        sub={t("mobile.last12m")}
      />
      <div className="mt-4 flex items-end gap-1.5 h-[120px]">
        {points.slice(-12).map((p) => (
          <div key={p.month} className="flex-1 flex flex-col items-center gap-1 min-w-0">
            <div className="w-full flex items-end justify-center gap-[2px] h-[96px]">
              {isMeasured(p) ? (
                <>
                  <div
                    className="w-1/2 rounded-t-[2px] bg-income"
                    style={{ height: `${(p.income! / max) * 100}%` }}
                    title={formatEur(p.income, "sum")}
                  />
                  <div
                    className="w-1/2 rounded-t-[2px] bg-expense"
                    style={{ height: `${(p.expenses! / max) * 100}%` }}
                    title={formatEur(p.expenses, "sum")}
                  />
                </>
              ) : (
                /* An EMPTY COLUMN, not a flat one. The month keeps its width on the axis — it
                  still occupies a date — and says so with a dash where its bars would stand. */
                <span
                  className="self-end pb-1 text-[11.5px] leading-none text-text-subtle"
                  title={formatEur(null, "sum")}
                >
                  {NOT_MEASURED}
                </span>
              )}
            </div>
            <span className="text-[10.5px] font-semibold text-text-muted truncate w-full text-center">
              {fmtM(p.month).slice(0, 1)}
            </span>
          </div>
        ))}
      </div>
      <div className="mt-2 flex items-center gap-4 text-[11.5px] text-text-muted">
        <span className="inline-flex items-center gap-1.5">
          <span className="w-2.5 h-2.5 rounded-[3px] bg-income" />
          {t("mobile.income")}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="w-2.5 h-2.5 rounded-[3px] bg-expense" />
          {t("mobile.expenses")}
        </span>
      </div>
    </Card>
  );
}

/* ───────────────────────── Forecast (end of month) ───────────────────────── */
export function ForecastCardMobile() {
  const t = useT();
  const forecastQuery = useForecast();
  const forecast = readRecord(forecastQuery);
  const f = forecast.value;
  // An answer with no confidence level holds no forecast: `{}` drew "mobile.conf.undefined".
  const failed = forecast.failed || (f !== undefined && typeof f.confidence_level !== "string");
  if (failed)
    return (
      <MobileCardError
        icon={CalendarClock}
        title={t("mobile.forecastTitle")}
        onRetry={() => void forecastQuery.refetch()}
      />
    );
  if (!f || f.based_on_months === 0)
    return (
      <MobileCardEmpty
        icon={CalendarClock}
        title={t("mobile.forecastTitle")}
        line={t("mobile.emptyForecast")}
      />
    );
  /* A DAY COUNT NOT GIVEN IS NOT "DAY NULL" (#1788): with both counts withheld the card read
     "Day null of null" over an empty bar. The bar and its line wait for both counts. */
  const daysKnown = Number.isFinite(f.days_elapsed) && Number.isFinite(f.days_total);
  const progress = f.days_total > 0 ? (f.days_elapsed / f.days_total) * 100 : 0;
  /* WHAT THE CARD ANSWERS, as the desktop's Forecast card does since the owner's ruling of
     2026-08-04: the payment accounts at the end of the month, net worth only where the server
     could not work out the buffer. The phone kept the older answer, so a month that ends overdrawn
     read as the whole net worth, savings and property included. */
  const answersBalance = f.projected_balance != null && f.current_balance != null;
  const answerNow = answersBalance ? f.current_balance! : (f.current_net_worth ?? null);
  const answerEnd = answersBalance ? f.projected_balance! : (f.projected_net_worth ?? null);
  /* `null - null` is 0 IN JAVASCRIPT, which is how a withheld forecast printed "+€ 0,00 vs now"
     directly under a headline that had correctly dashed. Two elements of one card contradicting
     each other is worse than a single wrong figure: the reader sees that something is off and
     cannot tell which half to believe. */
  const delta = answerEnd != null && answerNow != null ? answerEnd - answerNow : null;
  return (
    <Card className="p-5">
      <SectionHeader
        icon={CalendarClock}
        title={t("mobile.forecastTitle")}
        right={
          <Pill
            tone={
              f.confidence_level === "high"
                ? "income"
                : f.confidence_level === "low"
                  ? "expense"
                  : "sage"
            }
          >
            {t(`mobile.conf.${f.confidence_level}`)}
          </Pill>
        }
      />
      <Amount className="block text-[30px] leading-[1.1] tracking-[-0.02em] mt-3 font-medium">
        {formatEur(answerEnd, "sum")}
      </Amount>
      {/* No line at all rather than a directionless one: `null < 0` is False, so the bare test
        would have drawn a green "+—" under the dash. */}
      {delta !== null && (
        /* `tabular` is this line's OWN guarantee. It had none: the gate was discharging it from
          the `<Amount>` block above, which is a different figure, and a comment moving it three
          lines further down was enough to expose that. */
        <div
          className={`num tabular text-[11.5px] mt-0.5 ${delta < 0 ? "text-expense" : "text-income"}`}
        >
          {delta < 0 ? "−" : "+"}
          {formatEur(Math.abs(delta), "row")} {t("mobile.forecastVsNow")}
        </div>
      )}
      {daysKnown && (
        <>
          <div className="mt-4 h-2 rounded-[3px] bg-bg-elevated overflow-hidden">
            <div
              className="h-full rounded-full bg-accent"
              style={{ width: `${Math.min(progress, 100)}%` }}
            />
          </div>
          <div className="mt-1.5 text-[11.5px] text-text-muted">
            {t("mobile.forecastProgress", { elapsed: f.days_elapsed, total: f.days_total })}
          </div>
        </>
      )}
      <div className={`${TILES[2]} mt-4`}>
        <div className="bg-bg-tint rounded-[13px] p-3">
          <div className="label-micro mb-1">{t("mobile.forecastIncome")}</div>
          <Amount
            className={`block text-[17px] font-medium ${measuredInk(f.projected_income, "text-income")}`}
          >
            {formatEur(f.projected_income, "row")}
          </Amount>
        </div>
        <div className="bg-bg-tint rounded-[13px] p-3">
          <div className="label-micro mb-1">{t("mobile.forecastExpenses")}</div>
          <Amount
            className={`block text-[17px] font-medium ${measuredInk(f.projected_expenses, "text-expense")}`}
          >
            {/* No sign on a figure that is not there (#1792): a withheld one read "−—". */}
            {Number.isFinite(f.projected_expenses) && "−"}
            {formatEur(f.projected_expenses, "row")}
          </Amount>
        </div>
      </div>
    </Card>
  );
}

/* ───────────────────────── Net worth trend (12m) ───────────────────────── */
export function NetWorthTrendCard() {
  const t = useT();
  // Twelve WHOLE months, the same definition the head's "Laatste 12 maanden" claims — this read
  // the first of THIS month a year back, which is thirteen of them.
  const pointsQuery = useNetWorthHistory({ from_date: lastWholeMonths(12) });
  const { rows: points, failed } = readList(pointsQuery);
  if (failed)
    return (
      <MobileCardError
        icon={TrendingUp}
        title={t("mobile.netWorthTrendTitle")}
        onRetry={() => void pointsQuery.refetch()}
      />
    );
  if (points.length < 2)
    return (
      <MobileCardEmpty
        icon={TrendingUp}
        title={t("mobile.netWorthTrendTitle")}
        line={t("mobile.emptyNetWorth")}
      />
    );
  /* A GAP IS NOT A TROUGH — `Math.min` coerces a withheld balance to 0 and flattens the whole
     line against the top of the box. The scale comes from what was measured. */
  const vals = points.map((p) => p.balance);
  const extent = measuredExtent(vals);
  if (!extent)
    return (
      <MobileCardEmpty
        icon={TrendingUp}
        title={t("mobile.netWorthTrendTitle")}
        line={t("mobile.emptyNetWorth")}
      />
    );
  const min = extent.min,
    max = extent.max;
  const span = max - min || 1;
  const W = 320,
    H = 90;
  /* PLACED ON TIME, not on index. `i / (n - 1)` is the hand-built form of a category axis: a
     five-day hole took zero width, so a line over seventy-six days with a gap was drawn exactly
     as wide as one over seventy-one consecutive days — and every distance between two readings
     came out equal, on a shape whose only subject is how fast something moved. Arithmetic, not a
     look: this changes where the points sit, nothing about how the card is drawn. */
  const firstTs = parseIsoDate(points[0]!.date).getTime();
  const width = parseIsoDate(points[points.length - 1]!.date).getTime() - firstTs || 1;
  const x = (iso: string) => ((parseIsoDate(iso).getTime() - firstTs) / width) * W;
  const y = (v: number) => H - ((v - min) / span) * (H - 8) - 4;
  /* ONE RUN PER STRETCH OF MEASURED DAYS: a polyline has no gap notation, so a withheld day ends
     the current run rather than being plotted. `y(null)` is arithmetic in JavaScript and drew a
     dive to the floor and back — a movement a reader has every reason to believe. The fill is
     built per run for the same reason: an area closed across the gap paints a level nobody
     measured, and the fill is the half that reads as the standing height. */
  const runs: string[][] = [];
  for (const p of points) {
    if (p.balance === null || !Number.isFinite(p.balance)) {
      if (runs.length && runs[runs.length - 1]!.length) runs.push([]);
      continue;
    }
    if (!runs.length) runs.push([]);
    runs[runs.length - 1]!.push(`${x(p.date)},${y(p.balance)}`);
  }
  const lines = runs.filter((r) => r.length > 1).map((r) => r.join(" "));
  const opening = vals[0] ?? null;
  const closing = vals[vals.length - 1] ?? null;
  // A difference is only as answerable as its two ends.
  const delta =
    opening == null || closing == null ? null : sumAmounts([closing, -opening], getBaseCurrency());
  return (
    <Card className="p-5">
      <SectionHeader
        icon={TrendingUp}
        title={t("mobile.netWorthTrendTitle")}
        sub={t("mobile.last12m")}
        right={
          /* ZERO IS NEITHER. Twelve months that ended where they started took the income ink and
             a "+" in front of a zero, which reads as a gain about a line that did not move —
             the same flavour the Beleggingen card carried. `showPlus` puts a sign only above
             zero and the minus only below it, so the one case that has no direction gets no
             claim about one, in the neutral ink. */
          <span
            className={`text-[13px] font-semibold tabular ${
              delta == null
                ? "text-text-secondary"
                : delta > 0
                  ? "text-income"
                  : delta < 0
                    ? "text-expense"
                    : "text-text-secondary"
            }`}
          >
            {formatEur(delta, "row", undefined, true)}
          </span>
        }
      />
      <svg
        viewBox={`0 0 ${W} ${H}`}
        width="100%"
        height="100"
        className="mt-4 overflow-visible"
        aria-hidden="true"
      >
        {/* One shape per run — see the comment on `runs` above: a single polygon over the whole
          window would close the fill across a day nobody measured. */}
        {lines.map((run, i) => (
          <polygon
            key={`fill-${i}`}
            points={`${run} ${run.split(" ").pop()!.split(",")[0]},${H} ${run.split(" ")[0]!.split(",")[0]},${H}`}
            className={delta != null && delta < 0 ? "fill-expense/10" : "fill-income/10"}
          />
        ))}
        {lines.map((run, i) => (
          <polyline
            key={`line-${i}`}
            points={run}
            fill="none"
            className={delta != null && delta < 0 ? "stroke-expense" : "stroke-income"}
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        ))}
      </svg>
      {/* Both ends of the same line, so both read the same way. Net worth is a rollup, not an
          account balance — it takes no cents even though it looks like one. */}
      <div className="mt-2 flex items-center justify-between text-[11.5px]">
        <span className="text-text-muted">{formatEur(vals[0], "sum")}</span>
        <Amount className="font-semibold">{formatEur(vals[vals.length - 1], "sum")}</Amount>
      </div>
    </Card>
  );
}

/* ───────────────────────── Category trend (heat ribbon) ───────────────────────── */
export function CategoryTrendCardMobile() {
  const t = useT();
  const catName = useCategoryName();
  // The delivered five-step ramp, not a generated one. This card used to mix its own scale out
  // of the accent, so it drifted the moment the accent moved — and v4.0 moves it to ink, which
  // would have washed every cell from black to paper. Same ramp and same bucketing as the
  // desktop ribbon; a heat cell means the same thing on both.
  const { HEAT } = useChartColors();
  // The installation's day (#1834), not the browser's: the year and the running month below.
  const today = installationToday();
  const year = today.getFullYear();
  const rowsQuery = useMultiCategoryTrend(year);
  const { rows, failed } = readList(rowsQuery);
  const active = rows.filter((r) => r.months.some((m) => m != null && m > 0)).slice(0, 8);
  if (failed)
    return (
      <MobileCardError
        icon={Grid3x3}
        title={t("mobile.categoryTrendTitle")}
        onRetry={() => void rowsQuery.refetch()}
      />
    );
  if (active.length === 0)
    return (
      <MobileCardEmpty
        icon={Grid3x3}
        title={t("mobile.categoryTrendTitle")}
        line={t("mobile.emptyCategoryTrend")}
      />
    );
  const mLabels = Array.from({ length: 12 }, (_, i) =>
    new Intl.DateTimeFormat(getActiveBcp47(), { month: "narrow" }).format(new Date(year, i, 1)),
  );
  /* NEITHER END OF THE YEAR THAT NOBODY OBSERVED (#1687), the desktop ribbon's two bounds. Measured
     on a fresh instance: a ledger begun on 30 September drew January to August as filled cells, the
     mark for a month with nothing spent, and November and December the same way. The server names
     the ledger's first month (`observed_from_month`, one value for the whole answer, 1-based); the
     months after the running one have not happened. Both take the unmeasured track below. */
  const firstObserved = Math.max(0, (rows[0]?.observed_from_month ?? 1) - 1);
  const firstFuture = today.getMonth() + 1;
  return (
    <Card className="p-5">
      <SectionHeader icon={Grid3x3} title={t("mobile.categoryTrendTitle")} sub={String(year)} />
      <div className="mt-4 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        <div className="min-w-[300px]">
          <div className="grid grid-cols-[88px_repeat(12,1fr)] gap-[3px] mb-1">
            <span />
            {mLabels.map((m, i) => (
              <span
                key={i}
                /* The phone's rung for the same axis (R23: 10.5), and the same ink as the
                   desktop strip — `--ink3`, our `text-text-muted`. Subtle is for what can be
                   left out without losing information, and these name the columns. */
                className="text-[10.5px] font-semibold text-text-muted text-center"
              >
                {m}
              </span>
            ))}
          </div>
          {active.map((r) => {
            const rowMax = Math.max(1, ...r.months.filter((m): m is number => m != null));
            return (
              <div
                key={r.category_id}
                className="grid grid-cols-[88px_repeat(12,1fr)] gap-[3px] items-center mb-[3px]"
              >
                <span className="text-[11.5px] font-semibold truncate pr-1">
                  {displayCategoryName(catName(r.category_id, r.category_name), t)}
                </span>
                {r.months.map((served, i) => {
                  const v = i < firstObserved || i >= firstFuture ? null : served;
                  return (
                    <div
                      key={i}
                      className="h-[16px] rounded-[3px]"
                      /* A month NOT MEASURED (#1349) draws the empty track the desktop ribbon uses
                       for it, and its title is the dash: a filled cell here is a measured zero. */
                      style={
                        v == null
                          ? {
                              background: "transparent",
                              boxShadow: "inset 0 0 0 1px rgb(var(--c-border-soft))",
                            }
                          : {
                              background:
                                v > 0 ? heatFor(v, rowMax, HEAT) : "rgb(var(--c-bg-elevated))",
                            }
                      }
                      title={v == null ? formatEur(null, "sum") : v > 0 ? formatEur(v, "sum") : ""}
                    />
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>
    </Card>
  );
}

/* ───────────────────────── Investments ───────────────────────── */
export function InvestmentsCardMobile() {
  const t = useT();
  const invQuery = useInvestments(false);
  const { rows, failed } = readList(invQuery);
  const inv = rows.filter((i) => i.is_active);
  // Summed on the server in the base (#1850); no reason line on the phone, not yet designed.
  const totalsQuery = useInvestmentSummary();
  const { value: totals, failed: totalsFailed } = readRecord(totalsQuery);
  // A read that failed has not shown there is nothing to hold, so the card stays and says so.
  if (failed || totalsFailed)
    return (
      <MobileCardError
        icon={Landmark}
        title={t("mobile.investmentsTitle")}
        onRetry={() => {
          void invQuery.refetch();
          void totalsQuery.refetch();
        }}
      />
    );
  // The summary is waited for as the list is: a figure still on its way is not a withheld one.
  if (inv.length === 0 || !totals) return null;
  const base = totals.base_currency ?? getBaseCurrency();
  const value = totals.value ?? null;
  // What the holdings with a cost gained on it: one without a cost counts at its value. Without a
  // cost there is no return, never one from zero (#456): where no holding has one the card shows
  // none, as the desktop card does (#2825, INV-4); a cost the server withheld is a withheld figure.
  const noCost = totals.cost != null && totals.cost <= 0;
  const pnl = totals.cost == null ? null : sumAmounts([totals.priced_value, -totals.cost], base);
  // What prints as €0 is neither a gain nor a loss (#559): the row figure is whole units, so a return
  // under half a unit takes no sign, as on the desktop card, and the plain ink. The sign is the
  // formatter's (R12), which decides it on what prints.
  const level = pnl !== null && Math.abs(pnl) < 0.5;
  return (
    <Card className="p-5">
      <SectionHeader
        icon={Landmark}
        title={t("mobile.investmentsTitle")}
        right={
          noCost ? undefined : (
            <span
              className={`text-[13px] font-semibold ${measuredInk(pnl, level ? "text-text-primary" : pnl !== null && pnl < 0 ? "text-expense" : "text-income")}`}
            >
              {formatEur(pnl, "row", base, true)}
            </span>
          )
        }
      />
      <Amount className="block text-[23px] leading-[1.1] tracking-[-0.02em] mt-3 mb-1 font-medium">
        {formatEur(value, "sum", base)}
      </Amount>
      <div className="mt-3 flex flex-col gap-2.5">
        {inv.slice(0, 6).map((i) => (
          <div
            key={i.id}
            className="flex items-center justify-between py-2 border-t border-border-soft first:border-t-0"
          >
            <div className="min-w-0 pr-2">
              <div className="font-semibold text-[13px] truncate">{i.name}</div>
              <div className="text-[11.5px] text-text-muted">{t(`mobile.invKind.${i.kind}`)}</div>
            </div>
            <Amount className="text-[13px] font-medium shrink-0">
              {formatEur(i.current_value, "row", i.currency)}
            </Amount>
          </div>
        ))}
      </div>
    </Card>
  );
}

/* ───────────────────────── Currency exposure (hidden when single-currency) ───────────────────────── */
export function CurrencyExposureCardMobile() {
  const t = useT();
  /* THE BASE IS NOT AN EXPOSURE (#765 §7; the base, not the euro, since #1849): the same filter
     and the same threshold as the desktop card, so the two screens agree on when this card exists. */
  const exposureQuery = useCurrencyExposure();
  const exposure = readList(exposureQuery);
  const rows = exposure.rows.filter((row) => row.currency !== row.base_currency);
  // As the investments card: a failed read has not shown there is nothing foreign to hold.
  if (exposure.failed)
    return (
      <MobileCardError
        icon={Coins}
        title={t("mobile.currencyTitle")}
        onRetry={() => void exposureQuery.refetch()}
      />
    );
  if (rows.length === 0) return null;
  /* THE CARD ABOUT FOREIGN CURRENCY, summing converted amounts — so the hole is guaranteed to
     turn up here. `s + null` is `s + 0`, which understated the total and therefore every bar
     measured against it. Withheld whole; the rows keep their codes and their own amounts. */
  const complete = rows.every((r) => r.balance_base !== null && Number.isFinite(r.balance_base));
  const total = complete ? rows.reduce((s, r) => s + r.balance_base!, 0) : null;
  return (
    <Card className="p-5">
      <SectionHeader icon={Coins} title={t("mobile.currencyTitle")} />
      <div className="mt-4 flex flex-col gap-2.5">
        {rows.map((r) => (
          <div key={r.currency}>
            <div className="flex items-center justify-between mb-1">
              <span className="text-[13px] font-semibold">{r.currency}</span>
              <Amount className="text-[11.5px] text-text-secondary">
                {formatEur(r.balance_base, "row")}
              </Amount>
            </div>
            {/* No bar rather than a bar of nothing: a share of a total nobody knows is not
              a share, and a zero-width bar reads as "none of it". */}
            {total != null && total > 0 && r.balance_base != null && (
              <Bar pct={(r.balance_base / total) * 100} tone="sage" />
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}
