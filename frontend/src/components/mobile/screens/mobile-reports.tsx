"use client";

import { useMemo, useState } from "react";
import { BarChart3, Tag, Landmark, TrendingUp, TrendingDown, ChevronRight } from "lucide-react";
import {
  useAnnualReport,
  useCategoryBreakdownFull,
  useIncomeSources,
  useNetWorthHistory,
  useCategoryTrend,
  useCategoryName,
  useFirstWholeMonth,
} from "@/hooks/use-api";
import { isWholeMonth } from "@/lib/ledger-bounds";
import { installationToday } from "@/lib/dates";
import { CATEGORY_MUTED_PALETTE, CATEGORY_NEUTRAL } from "@/lib/colors";
import { categoryMarkColor } from "@/lib/category-family";
import { byAmountThenId } from "@/lib/rank";
import { useT } from "@/lib/i18n/context";
import {
  NOT_MEASURED,
  formatAxisLabel,
  formatEur,
  formatPercent,
  formatRangeDates,
  lastWholeMonths,
  measuredExtent,
  measuredInk,
  parseIsoDate,
} from "@/lib/utils";
import { CATEGORY_MARK_HAIRLINE } from "@/components/ui/category-mark";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { getBaseCurrency } from "@/lib/installation-region";
import { amountOf, divideMinor, minorOf, sumAmounts } from "@/lib/money";
import {
  Card,
  Label,
  Amount,
  Pill,
  Bar,
  LoadErrorCard,
  THUMB_HEIGHT,
  TILES,
} from "@/components/mobile/mobile-ui";
import { ErrorState } from "@/components/dashboard/error-state";
import { normalizeIncomeSources } from "@/components/dashboard/income-sources";
import { readList, readRecord } from "@/components/mobile/answer-shape";
import {
  MobilePeriodPill,
  defaultPeriod,
  resolvePeriod,
} from "@/components/mobile/mobile-period-picker";

// Mirrors lib/types.ts: a figure is null when its currency has no rate. formatEur prints the
// dash for a null, so a withheld month reads as withheld and never as an empty one.
type AnnualMonth = {
  month: number;
  income: number | null;
  expenses: number | null;
  net: number | null;
};
type Tab = "overview" | "categories" | "networth" | "cashflow";
/** The breakdown's two totals (#1685): the period's whole spending and the part of it in no
 *  category. Null where the server withheld one. */
type Spend = { total: number | null; uncategorized: number | null };

/** The whole a category's share is measured against, or null when there is none to measure:
 *  withheld, or nothing spent. */
function wholeSpend(total: number | null): number | null {
  return total != null && Number.isFinite(total) && total > 0 ? total : null;
}
// The Papier ladder, not a private list. This was seven off-palette hexes, so the one
// chart on the mobile reports screen showed colours nothing else in the product uses —
// and no palette change reached it.
const DONUT_FALLBACK = CATEGORY_MUTED_PALETTE;

/** The ink a two-directional figure gets, or none when nobody measured it.
 *
 *  `(value ?? 0) < 0 ? expense : income` painted an unmeasured net in the income green, so a
 *  household whose year could not be valued read a confident, positive-looking em-dash. The
 *  neutral case is an empty class on purpose: it inherits the surrounding ink rather than
 *  inventing a third colour for it, which is what `polarityInk` does on the printed page.
 */
function netTone(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "";
  return value < 0 ? "text-expense" : "text-income";
}

function Sum({ label, value, tone }: { label: string; value: string; tone: string }) {
  return (
    <div>
      <Label className="!text-[10.5px] mb-1">{label}</Label>
      <Amount className={`block text-[23px] font-medium ${tone}`}>{value}</Amount>
    </div>
  );
}

export function MobileReports() {
  const t = useT();
  const [periodSel, setPeriodSel] = useState(defaultPeriod());
  const period = resolvePeriod(periodSel, t);
  const year = Number(period.to_date.slice(0, 4));
  const pf = { from_date: period.from_date, to_date: period.to_date };
  const [tab, setTab] = useState<Tab>("overview");

  const annualQuery = useAnnualReport(year);
  /* A FAILED READ IS NOT A DASH ON ITS OWN (#1788): with the year's read failing, the three
     totals drew dashes and each tab its empty sentence, and nothing said a read had failed. */
  const { value: annual, failed: annualFailed } = readRecord(annualQuery);
  /* THE SAME RULE AS THE DESKTOP REPORT TAB, and it is applied once here rather than inside
     `MonthlyChart`, because two tabs draw that chart from the same array. `/dashboard/annual`
     stops SUMMING at the last elapsed month but still returns twelve rows, so an unfinished year
     arrives with real 0/0/0 months on the end — and this file's own comment two rows below the
     chart says what that means: a bar of height zero is a drawing of the number zero. Stated on
     the DATE, never on "the last month holding a figure": a current month with nothing booked
     yet, and a past year whose ledger stops in October, both really did happen. */
  const elapsedMonths = (() => {
    const now = installationToday();
    if (year < now.getFullYear()) return 12;
    if (year > now.getFullYear()) return 0;
    return now.getMonth() + 1;
  })();
  /* NOR A MONTH BEFORE THE LEDGER (#1538), the same rule from the other end. On a ledger that
     began on 23 September the running line lay on EUR 0 from January to August: eight months drawn
     as measured zeros nobody could have measured. The chart starts at the month of the server's
     first day on the cashflow filter these months count (#1975); with no booking there it has no
     month to draw, and the tiles, which the server fills with 0/0/0 then, take the dash. A start
     not known yet drops nothing: the query has not landed, and `coveredDays` says the same. */
  const earliest = useFirstWholeMonth().data?.cashflow_first_day;
  const noLedger = earliest === null;
  const ledgerMonth = earliest ? earliest.slice(0, 7) : "";
  const annualMonths = (annual?.months ?? []).filter(
    (m) =>
      !noLedger &&
      m.month <= elapsedMonths &&
      `${year}-${String(m.month).padStart(2, "0")}` >= ledgerMonth,
  );
  const totals = noLedger ? undefined : annual;
  /* THE WHOLE ANSWER, TOTALS INCLUDED (#1685): every share below is a share of `total_spend`, the
     period's spending as the Expenses figure counts it, and not of the categorised slices alone. */
  const breakdownQuery = useCategoryBreakdownFull(pf);
  const { value: breakdownAnswer, failed: breakdownAnswerFailed } = readRecord(breakdownQuery);
  const { rows: breakdown, failed: breakdownRowsFailed } = readList(
    breakdownQuery,
    (answer) => answer.items,
  );
  const breakdownFailed = breakdownAnswerFailed || breakdownRowsFailed;
  const spend = {
    total: breakdownAnswer?.total_spend ?? null,
    uncategorized: breakdownAnswer?.uncategorized_total ?? null,
  };
  const retryBreakdown = () => void breakdownQuery.refetch();

  const netDelta =
    annual?.prev_year_net != null && annual.prev_year_net !== 0 && annual.total_net !== null
      ? ((annual.total_net - annual.prev_year_net) / Math.abs(annual.prev_year_net)) * 100
      : null;
  /* The SHARED range formatter. This built both ends itself with `day: "2-digit"` — which
     nothing else in the app does — and put the year on the right end only, so a range reading
     "01 jan – 31 dec 2026" left the left end undated. formatRangeDates keeps the two ends in
     one form, and its day is unpadded like every other date here. */
  const range = formatRangeDates(period.from_date, period.to_date);
  const rangeLabel = `${range.from} – ${range.to}`;

  const TABS: { id: Tab; icon: typeof BarChart3 }[] = [
    { id: "overview", icon: BarChart3 },
    { id: "categories", icon: Tag },
    { id: "networth", icon: Landmark },
    { id: "cashflow", icon: TrendingUp },
  ];

  return (
    <div className="flex flex-col gap-3.5">
      {/* title + period */}
      <div className="flex items-center justify-between">
        <h1 className="font-display text-[23px] leading-none">{t("bottomNav.reports")}</h1>
        <MobilePeriodPill sel={periodSel} onChange={setPeriodSel} />
      </div>
      {/* WHERE REPORTS ARE REALLY MADE (#644, owner 20 September 2026, point 31 A): one line, until the
          post-launch splinter retires this screen. The phone reads a summary; the builder is desktop. */}
      <p className="text-[13px] leading-[1.4] text-text-muted" data-reports-on-desktop="">
        {t("mobile.reportsOnDesktop")}
      </p>

      {/* summary */}
      <Card className="p-[18px]">
        {annualFailed ? (
          <ErrorState onRetry={() => void annualQuery.refetch()} />
        ) : (
          <div className="flex flex-wrap justify-between gap-x-2 gap-y-3">
            {/* NO `?? 0` ON A FIGURE THE SERVER WITHHELD.
              `formatEur` returns the em-dash for a null, which is the whole point of routing
              this through the shared formatter — and a `?? 0` in front of it takes that
              decision away before the formatter ever sees the null. The backend withholds
              these three on purpose (`dashboard_reports.py`, via `fx.finite_or_none`) when a
              currency has no rate. Measured on this very screen: the three tiles printed
              "EUR 0,00" while the month table three rows down printed the em-dash for the same
              three figures — one screen, two answers.

              The net tile's TONE goes with them. Income and expense are one-directional, so
              their ink is a column identity and survives an unmeasured value; `net` is
              two-directional, so its ink is a claim about the value, and a value nobody
              measured has no side to be on. A green em-dash claims a direction the figure
              does not have. */}
            <Sum
              label={t("mobile.income")}
              value={formatEur(totals?.total_income, "sum")}
              tone="text-income"
            />
            <Sum
              label={t("mobile.expenses")}
              value={formatEur(totals?.total_expenses, "sum")}
              tone="text-expense"
            />
            <Sum
              label={t("mobile.net")}
              value={formatEur(totals?.total_net, "sum")}
              tone={netTone(totals?.total_net)}
            />
          </div>
        )}
        <div className="flex items-center justify-between border-t border-border-soft mt-3.5 pt-3">
          <span className="text-[11.5px] text-text-muted">
            {String(year)} · {rangeLabel}
          </span>
          {netDelta != null && (
            <Pill tone={netDelta < 0 ? "expense" : "income"}>
              {netDelta < 0 ? (
                <TrendingDown size={11} strokeWidth={2.4} />
              ) : (
                <TrendingUp size={11} strokeWidth={2.4} />
              )}
              {formatPercent(Math.abs(netDelta))}
            </Pill>
          )}
        </div>
      </Card>

      {/* THE TWO EXPORT BUTTONS ARE GONE WITH THE OLD REPORT PRODUCT (#734): they downloaded a
          year report drawn server-side that no other surface used any more. Exporting happens
          in the report builder until #644 brings its templates to this screen. */}

      {/* tab switcher */}
      <div className="flex gap-1.5 bg-bg-segment rounded-2xl p-1.5">
        {TABS.map(({ id, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`flex-1 h-11 rounded-xl flex items-center justify-center transition-colors ${tab === id ? "bg-bg-surface shadow-soft text-accent" : "text-text-subtle"}`}
            aria-label={t(`mobile.tab.${id}`)}
          >
            <Icon size={19} strokeWidth={1.8} />
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <OverviewTab
          year={year}
          months={annualMonths}
          totalIncome={annual?.total_income ?? null}
          totalExpenses={annual?.total_expenses ?? null}
          totalNet={annual?.total_net ?? null}
          breakdown={breakdown}
          spend={spend}
          onBreakdownRetry={breakdownFailed ? retryBreakdown : null}
        />
      )}
      {tab === "categories" &&
        (breakdownFailed ? (
          <LoadErrorCard onRetry={retryBreakdown} />
        ) : (
          <CategoriesTab breakdown={breakdown} spend={spend} year={year} />
        ))}
      {tab === "networth" && <NetWorthTab />}
      {tab === "cashflow" &&
        (annualFailed ? (
          <LoadErrorCard onRetry={() => void annualQuery.refetch()} />
        ) : (
          <CashflowTab year={year} months={annualMonths} pf={pf} />
        ))}
    </div>
  );
}

/* ───────────────────── Overview ───────────────────── */
function OverviewTab({
  year,
  months,
  totalIncome,
  totalExpenses,
  totalNet,
  breakdown,
  spend,
  onBreakdownRetry,
}: {
  year: number;
  months: AnnualMonth[];
  totalIncome: number | null;
  totalExpenses: number | null;
  totalNet: number | null;
  breakdown: import("@/lib/types").CategoryBreakdown[];
  spend: Spend;
  /** Set when the category read failed: the card says so where the donut would stand. */
  onBreakdownRetry: (() => void) | null;
}) {
  const t = useT();
  const catName = useCategoryName();
  const monthFmt = new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" });
  const monthShort = new Intl.DateTimeFormat(getActiveBcp47(), { month: "short" });
  const { total: spendTotal, uncategorized } = spend;
  const donut = useMemo(
    () => buildDonut(breakdown, { total: spendTotal, uncategorized }, t, catName),
    [breakdown, spendTotal, uncategorized, t, catName],
  );
  return (
    <>
      {/* No month to draw is no chart (#1538): an empty grid under the year's title still reads as
        a chart, of nothing. */}
      {months.length > 0 && (
        <Card className="p-5">
          <div className="text-[17px] font-bold tracking-[-0.01em]">
            {t("mobile.monthlyOverview", { year })}
          </div>
          <div className="text-[11.5px] text-text-muted leading-snug mt-0.5">
            {t("mobile.monthlyChartSub")}
          </div>
          <MonthlyChart
            months={months}
            labels={(m) => monthShort.format(new Date(year, m - 1, 1))}
          />
        </Card>
      )}
      {onBreakdownRetry && <LoadErrorCard onRetry={onBreakdownRetry} />}
      {donut.length > 0 && (
        <Card className="p-5">
          <div className="text-[17px] font-bold tracking-[-0.01em]">{t("mobile.expenses")}</div>
          <div className="text-[11.5px] text-text-muted mt-0.5">{t("mobile.byCategory")}</div>
          <Donut slices={donut} />
        </Card>
      )}
      {months.some((m) => m.income || m.expenses || m.net === null) && (
        <Card className="p-5 max-[359px]:px-3">
          <div className="text-[17px] font-bold tracking-[-0.01em] mb-3.5">
            {t("mobile.monthlyData", { year })}
          </div>
          <div className={`grid ${MONTH_COLUMNS} gap-y-2 items-center label-micro pb-2`}>
            <span>{t("mobile.colMonth")}</span>
            <span className="text-right">{t("mobile.income")}</span>
            <span className="text-right">{t("mobile.expenses")}</span>
            <span className="text-right">{t("mobile.net")}</span>
          </div>
          {months
            .filter((m) => m.income || m.expenses || m.net === null)
            .map((m) => (
              <div
                key={m.month}
                className={`grid ${MONTH_COLUMNS} items-center py-2.5 border-t border-border-soft`}
              >
                <span className="font-semibold text-[13px] capitalize">
                  {monthFmt.format(new Date(year, m.month - 1, 1))}
                </span>
                <Amount className="text-right text-[13px] text-income">
                  {formatEur(m.income, "row")}
                </Amount>
                <Amount className="text-right text-[13px] text-expense">
                  {formatEur(m.expenses, "row")}
                </Amount>
                <Amount className={`text-right text-[13px] ${netTone(m.net)}`}>
                  {formatEur(m.net, "row")}
                </Amount>
              </div>
            ))}
          {/* 13 px, the rung of the rows above it: at 17 px "281,5K €" three times stood 22 px past this
              card's padding on a 360 px phone, and 1 px past the card itself (#2655). */}
          <div className={`grid ${MONTH_COLUMNS} items-center pt-3 border-t-2 border-border`}>
            <span className="font-bold text-[13px]">{t("mobile.total")}</span>
            <Amount className="text-right text-[13px] font-medium text-income">
              {formatEur(totalIncome, "row")}
            </Amount>
            <Amount className="text-right text-[13px] font-medium text-expense">
              {formatEur(totalExpenses, "row")}
            </Amount>
            <Amount className={`text-right text-[13px] font-medium ${netTone(totalNet)}`}>
              {formatEur(totalNet, "row")}
            </Amount>
          </div>
        </Card>
      )}
    </>
  );
}

/* ───────────────────── Categories (with drilldown) ───────────────────── */
function CategoriesTab({
  breakdown,
  spend,
  year,
}: {
  breakdown: import("@/lib/types").CategoryBreakdown[];
  spend: Spend;
  year: number;
}) {
  const t = useT();
  const catName = useCategoryName();
  /* ONE UNCATEGORIZED, THE DONUT'S (#2107): the remainder `buildDonut` draws, holding the row filed
     under Uncategorized and the spending with no category, stands in that row's place. */
  const filed = breakdown.find((c) => c.category_id === "cat_uncategorized");
  const uncategorizedLine: import("@/lib/types").CategoryBreakdown[] =
    filed || spend.uncategorized !== null
      ? [
          {
            ...(filed ?? { color: null, icon: null, percentage: 0, budget: 0, budget_used_pct: 0 }),
            category_id: "cat_uncategorized",
            category_name: t("categoryNames.cat_uncategorized"),
            parent_id: null,
            total: spend.uncategorized,
          },
        ]
      : [];
  const expenses = [
    ...breakdown.filter((c) => c.category_id !== "cat_uncategorized"),
    ...uncategorizedLine,
  ]
    .filter((c) => c.total === null || c.total > 0)
    // A subcategory is listed under its own name, as on the desktop waterfall (#1582): an item
    // carries its OWN spend, so dropping the children dropped their money, from `grand` too.
    // A TIE IS BROKEN ON THE ID (#514): this list is rendered in order and the
    // donut beside it cuts the same ranking at six. A withheld total is listed, last.
    .sort(
      byAmountThenId(
        (c) => c.total ?? -Infinity,
        (c) => c.category_id,
      ),
    );
  /* OF THE PERIOD'S WHOLE SPENDING (#1685), not of its categorised part: with spending outside any
     category the old sum made every share larger than it is. Unknown when the server withheld the
     total, and a share of an unknown total draws no bar. */
  const grand = wholeSpend(spend.total);
  const [selId, setSelId] = useState<string | null>(null);
  /* UNCATEGORIZED OPENS NO TREND (#2107): the per-month trend is read per category id, and the
     spending with no category has none, so under its line it drew only the filed row's months. */
  const opens = (id: string) => id !== "cat_uncategorized";
  const sel = expenses.find((c) => c.category_id === selId) ?? null;
  const trend = readList(useCategoryTrend(selId, year)).rows;
  const trendMax = Math.max(1, ...trend.flatMap((m) => (m.total === null ? [] : [m.total])));
  const { total: spendTotal, uncategorized } = spend;
  const donut = useMemo(
    () => buildDonut(breakdown, { total: spendTotal, uncategorized }, t, catName),
    [breakdown, spendTotal, uncategorized, t, catName],
  );

  if (expenses.length === 0)
    return (
      <Card className="p-6 text-center text-[13px] text-text-muted">
        {t("transactions.emptyTitle")}
      </Card>
    );
  return (
    <>
      {donut.length > 0 && (
        <Card className="p-5">
          <Donut slices={donut} />
        </Card>
      )}
      <Card className="px-4 py-0.5">
        {expenses.map((c) => (
          <button
            key={c.category_id}
            type="button"
            onClick={() =>
              opens(c.category_id) && setSelId(c.category_id === selId ? null : c.category_id)
            }
            className="w-full text-left py-3 border-t border-border-soft first:border-t-0"
          >
            <div className="flex items-center justify-between mb-1.5">
              <span className="flex items-center gap-2 text-[13px] font-semibold">
                <span
                  className="w-[11px] h-[11px] rounded-[3px]"
                  style={{
                    /* THE MARK BESIDE A NAME IS THE FAMILY'S COLOUR, computed from the id the way
                       every desktop mark is (#1237). `categories.color` is a column nobody can set
                       since the picker left with #1137, so a hex read from it was a colour that
                       existed nowhere else in the app. A category without a family is neutral. */
                    background: categoryMarkColor({ id: c.category_id, parent_id: c.parent_id }),
                    boxShadow: CATEGORY_MARK_HAIRLINE,
                  }}
                />
                {catName(c.category_id, c.category_name)}
              </span>
              <span className="flex items-center gap-1.5">
                <Amount className="text-[13px] text-text-secondary">
                  {formatEur(c.total, "row")}
                </Amount>
                {opens(c.category_id) && (
                  <ChevronRight
                    size={14}
                    className={`text-text-subtle transition-transform ${selId === c.category_id ? "rotate-90" : ""}`}
                  />
                )}
              </span>
            </div>
            {grand != null && c.total !== null && (
              <Bar pct={(c.total / grand) * 100} tone="expense" />
            )}
            {selId === c.category_id && sel && (
              <div
                className="mt-3 pt-2 border-t border-border-soft"
                onClick={(e) => e.stopPropagation()}
              >
                <div className="flex items-end gap-1 h-[70px]">
                  {trend.map((m) => (
                    <div key={m.month} className="flex-1 flex flex-col items-center gap-1">
                      <div
                        className="w-full rounded-t-[2px] bg-accent/70"
                        style={{
                          height: m.total === null ? 0 : `${(m.total / trendMax) * 56}px`,
                        }}
                        title={formatEur(m.total, "sum")}
                      />
                      <span className="text-[10.5px] text-text-muted">
                        {new Intl.DateTimeFormat(getActiveBcp47(), { month: "narrow" }).format(
                          new Date(year, m.month - 1, 1),
                        )}
                      </span>
                    </div>
                  ))}
                </div>
                {sel.budget > 0 && (
                  <div className="mt-3">
                    <div className="flex justify-between text-[11.5px] text-text-muted mb-1">
                      <span>{catName(sel.category_id, sel.category_name)}</span>
                      <span className="font-semibold">
                        {formatPercent(sel.budget_used_pct_rollup ?? Number.NaN)}
                      </span>
                    </div>
                    {/* The board's percentage; null where it withheld the ceiling (#2107). */}
                    {sel.budget_used_pct_rollup != null && (
                      <Bar
                        pct={sel.budget_used_pct_rollup}
                        tone={sel.budget_used_pct_rollup >= 100 ? "warn" : "sage"}
                      />
                    )}
                  </div>
                )}
              </div>
            )}
          </button>
        ))}
      </Card>
    </>
  );
}

/* ───────────────────── Net worth ───────────────────── */
function NetWorthTab() {
  const t = useT();
  const [frame, setFrame] = useState<"3m" | "6m" | "1y" | "all">("1y");
  const from = useMemo(() => {
    if (frame === "all") return undefined;
    /* WHOLE MONTHS, through the board's one definition. All three arms counted back from TODAY,
       so "3m" ran from the 13th to the 13th — two whole months and two halves — and the "1y" arm
       was the anniversary form her ruling of 13 August is about. `toISOString` also read the
       result in UTC, which west of Greenwich moves the start a day earlier. */
    return lastWholeMonths(frame === "3m" ? 3 : frame === "6m" ? 6 : 12);
  }, [frame]);
  const pointsQuery = useNetWorthHistory(from ? { from_date: from } : {});
  const { rows: points, failed } = readList(pointsQuery);
  if (failed) return <LoadErrorCard onRetry={() => void pointsQuery.refetch()} />;
  if (points.length < 2)
    return (
      <Card className="p-6 text-center text-[13px] text-text-muted">{t("mobile.nwEmpty")}</Card>
    );
  /* A GAP IS NOT A TROUGH. `Math.min` over a series holding a withheld balance returns 0 —
     JavaScript coerces the null — so one unconvertible day dropped this axis to zero and pressed
     every real reading flat against the top. `measuredExtent` reads the scale from what was
     actually measured; the withheld days break the line below instead of moving the axis. */
  const vals = points.map((p) => p.balance);
  const extent = measuredExtent(vals);
  if (!extent)
    return (
      <Card className="p-6 text-center text-[13px] text-text-muted">{t("mobile.nwEmpty")}</Card>
    );
  /* The ENDS of the window, which are not the same as the extremes: either can be withheld while
     the middle is fine, and each figure below follows only its own operands. */
  const current = vals[vals.length - 1] ?? null;
  const opening = vals[0] ?? null;
  const highest = extent.max;
  const lowest = extent.min;
  const min = lowest,
    max = highest,
    span = max - min || 1;
  const W = 320,
    H = 110;
  /* PLACED ON TIME, not on index. `i / (n - 1)` is the hand-built form of a category axis: a
     five-day hole took zero width, so a line over seventy-six days with a gap was drawn exactly
     as wide as one over seventy-one consecutive days — and every distance between two readings
     came out equal, on a shape whose only subject is how fast something moved. Arithmetic, not a
     look: this changes where the points sit, nothing about how the card is drawn. */
  const firstTs = parseIsoDate(points[0]!.date).getTime();
  const width = parseIsoDate(points[points.length - 1]!.date).getTime() - firstTs || 1;
  const x = (iso: string) => ((parseIsoDate(iso).getTime() - firstTs) / width) * W;
  const y = (v: number) => H - ((v - min) / span) * (H - 10) - 5;
  /* THE LINE BREAKS OVER A WITHHELD DAY rather than diving to the floor and back. A polyline has
     no gap notation, so each run of measured days becomes its own `<polyline>`; a null simply
     ends the current run. Without this `y(null)` computed a real coordinate — `(null - min)`
     is arithmetic in JavaScript — and drew two slopes nobody measured. */
  const runs: string[][] = [];
  for (const p of points) {
    const measured = typeof p.balance === "number" && Number.isFinite(p.balance);
    if (!measured) {
      if (runs.length && runs[runs.length - 1]!.length) runs.push([]);
      continue;
    }
    if (!runs.length) runs.push([]);
    runs[runs.length - 1]!.push(`${x(p.date)},${y(p.balance!)}`);
  }
  const lines = runs.filter((r) => r.length > 1).map((r) => r.join(" "));
  // A difference is only as answerable as its two ends.
  const delta = current == null || opening == null ? null : current - opening;
  return (
    <>
      <div className="flex gap-2">
        {(["3m", "6m", "1y", "all"] as const).map((f) => (
          <button
            key={f}
            type="button"
            onClick={() => setFrame(f)}
            className={`flex-1 h-9 rounded-full text-[11.5px] font-semibold border ${THUMB_HEIGHT} ${frame === f ? "bg-text-primary text-bg-base border-text-primary" : "bg-bg-surface text-text-secondary border-border"}`}
          >
            {t(`mobile.nwFrame.${f}`)}
          </button>
        ))}
      </div>
      <div className={TILES[3]}>
        <div className="bg-bg-surface border border-border rounded-[16px] p-3.5">
          <Label className="!text-[10.5px] mb-1">{t("mobile.nwCurrent")}</Label>
          <Amount className="block text-[17px] font-medium">{formatEur(current, "row")}</Amount>
        </div>
        <div className="bg-bg-surface border border-border rounded-[16px] p-3.5">
          <Label className="!text-[10.5px] mb-1">{t("mobile.nwHighest")}</Label>
          <Amount className="block text-[17px] font-medium text-income">
            {formatEur(highest, "row")}
          </Amount>
        </div>
        <div className="bg-bg-surface border border-border rounded-[16px] p-3.5">
          <Label className="!text-[10.5px] mb-1">{t("mobile.nwLowest")}</Label>
          <Amount className="block text-[17px] font-medium">{formatEur(lowest, "row")}</Amount>
        </div>
      </div>
      <Card className="p-5">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          width="100%"
          height="130"
          className="overflow-visible"
          aria-hidden="true"
        >
          {/* ONE SHAPE PER RUN, so the fill cannot close over a day nobody measured. A single
            polygon spanning the whole window would paint a level across the gap, and the fill is
            the half a reader takes for the standing height. */}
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
      </Card>
    </>
  );
}

/* ───────────────────── Cashflow ───────────────────── */
function CashflowTab({
  year,
  months,
  pf,
}: {
  year: number;
  months: AnnualMonth[];
  pf: { from_date: string; to_date: string };
}) {
  const t = useT();
  const active = months.filter((m) => m.income || m.expenses || m.net === null);
  const incomeQuery = useIncomeSources(pf);
  const { rows: rawSrcs, failed } = readList(incomeQuery);
  // The desktop card's rows (#2825, MOB-4): names tidied, two spellings of one payer one row.
  const incomeSrcs = useMemo(() => normalizeIncomeSources(rawSrcs), [rawSrcs]);
  // A withheld source stays, with the dash, last as the server sorts it (#2004).
  const top = incomeSrcs.filter((s) => s.total === null || s.total > 0).slice(0, 6);
  const totalInc =
    sumAmounts(
      incomeSrcs.map((x) => x.total),
      getBaseCurrency(),
    ) ?? Number.NaN;
  /* WHOLE MONTHS ONLY (#1687), the desktop's `MIN_WHOLE_MONTHS`. Measured on a fresh instance: a
     ledger begun on 30 September read "Negative months 2 · Avg net −€ 41", one day of September
     and two of October each counted and averaged as a month. A month counts once it has ended and
     the ledger already existed on its 1st, the server's rule for the cashflow scope (#1744); below
     one such month the three tiles print the dash, not a count of nought beside months with
     figures in them.
     NOT ONLY ON DAY ONE, and that is the rule rather than a side effect: the running month no
     longer counts on any ledger, and this tab is a calendar year where the desktop card is a
     rolling twelve months, so every January the running year has no month that has ended and the
     three tiles read the dash on every installation, however long its history. */
  const MIN_WHOLE_MONTHS = 1;
  const firstWhole = useFirstWholeMonth().data?.cashflow;
  const thisMonth = lastWholeMonths(1);
  const whole = (m: AnnualMonth) => {
    const key = `${year}-${String(m.month).padStart(2, "0")}`;
    return `${key}-01` < thisMonth && isWholeMonth(firstWhole, key);
  };
  // "How many months ended positive" is a count of the whole months, and A WHOLE MONTH WHOSE
  // CURRENCY HAS NO RATE IS A GAP (#2011): left out, it moved the count and the average with no
  // mark on either. One withholds all three tiles, as the desktop card withholds its average.
  const counted = active.filter(whole);
  const measured = counted.filter((m): m is AnnualMonth & { net: number } => m.net !== null);
  const enough = measured.length >= MIN_WHOLE_MONTHS && measured.length === counted.length;
  const pos = enough ? measured.filter((m) => m.net >= 0).length : null;
  const neg = enough ? measured.filter((m) => m.net < 0).length : null;
  // And with no month measured there is no average (#1581): not € 0, in the income ink.
  const netSum = minorOf(
    sumAmounts(
      measured.map((m) => m.net),
      getBaseCurrency(),
    ),
    getBaseCurrency(),
  );
  const avgNet = enough && netSum !== null ? amountOf(divideMinor(netSum, measured.length)) : null;
  const monthShort = new Intl.DateTimeFormat(getActiveBcp47(), { month: "short" });
  if (failed) return <LoadErrorCard onRetry={() => void incomeQuery.refetch()} />;
  return (
    <>
      <div className={TILES[3]}>
        <Stat
          label={t("mobile.cfPositive")}
          value={pos === null ? NOT_MEASURED : String(pos)}
          tone={measuredInk(pos, "text-income")}
        />
        <Stat
          label={t("mobile.cfNegative")}
          value={neg === null ? NOT_MEASURED : String(neg)}
          tone={measuredInk(neg, "text-expense")}
        />
        {/* Its dash in the same muted ink as the two beside it: `netTone(null)` is no class at
            all, which left the third dash in the primary ink of a measured figure. */}
        <Stat
          label={t("mobile.cfAvgNet")}
          value={formatEur(avgNet, "sum")}
          tone={measuredInk(avgNet, netTone(avgNet))}
        />
      </div>
      {months.length > 0 && (
        <Card className="p-5">
          <div className="text-[17px] font-bold tracking-[-0.01em] mb-1">
            {t("mobile.monthlyOverview", { year })}
          </div>
          <MonthlyChart
            months={months}
            labels={(m) => monthShort.format(new Date(year, m - 1, 1))}
          />
        </Card>
      )}
      {top.length > 0 && (
        <Card className="p-5">
          <div className="text-[17px] font-bold tracking-[-0.01em]">
            {t("mobile.incomeSourcesTitle")}
          </div>
          <div className="mt-4 flex flex-col gap-3">
            {top.map((s) => (
              <div key={s.name}>
                <div className="flex items-center justify-between mb-1">
                  <span className="text-[13px] font-semibold truncate pr-2">{s.name}</span>
                  <Amount
                    className={`text-[11.5px] shrink-0 ${measuredInk(s.total, "text-income")}`}
                  >
                    {formatEur(s.total, "row")}
                  </Amount>
                </div>
                <Bar
                  pct={
                    Number.isFinite(totalInc) && totalInc > 0 && s.total !== null
                      ? (s.total / totalInc) * 100
                      : 0
                  }
                  tone="income"
                />
              </div>
            ))}
          </div>
        </Card>
      )}
    </>
  );
}

function Stat({ label, value, tone }: { label: string; value: string; tone: string }) {
  return (
    <div className="bg-bg-surface border border-border rounded-[16px] p-3.5">
      <Label className="!text-[10.5px] mb-1">{label}</Label>
      <Amount className={`block text-[17px] font-medium ${tone}`}>{value}</Amount>
    </div>
  );
}

/* ───────────────────── shared chart bits ───────────────────── */
function buildDonut(
  breakdown: import("@/lib/types").CategoryBreakdown[],
  spend: Spend,
  t: (key: string) => string,
  /* HANDED IN, because this is a plain function and cannot call a hook. `useCategoryName` returns
     `(id, fallback) => string` for exactly this. `Donut` below is the wrong place: it receives
     flattened slices with no id at all. */
  catName: (id: string, fallback: string) => string,
) {
  /* A SHARE OF THE WHOLE SPENDING (#1685). The slices were shares of the categorised part, so they
     came to 100 % with the spending outside any category drawn nowhere. They are shares of
     `total_spend` now, and that remainder is a slice of its own, joining the others as an ordinary
     post the way the desktop waterfall takes it — so the slices come to the whole again. No whole
     known, no donut: a share of a withheld total is not a share, and a withheld slice is a gap. */
  const grand = wholeSpend(spend.total);
  if (grand == null || spend.uncategorized == null || breakdown.some((c) => c.total === null))
    return [];
  const expenses = breakdown
    // The Categories tab's rule (#1582): a subcategory that spent is a slice of its own.
    .flatMap((c) =>
      c.total !== null && c.total > 0 && c.category_id !== "cat_uncategorized"
        ? [{ id: c.category_id, name: catName(c.category_id, c.category_name), total: c.total }]
        : [],
    );
  /* ONE UNCATEGORIZED SLICE, AND IT IS THE REMAINDER (#2011): `uncategorized` holds the spending
     with no category AND the row filed under Uncategorized, so that row is drawn through it. */
  if (spend.uncategorized > 0.005)
    expenses.push({
      id: "cat_uncategorized",
      name: t("categoryNames.cat_uncategorized"),
      total: spend.uncategorized,
    });
  // Six named slices and a remainder: a tie decides which six (#514).
  expenses.sort(
    byAmountThenId(
      (c) => c.total,
      (c) => c.id,
    ),
  );
  const top = expenses.slice(0, 6);
  const restTotal =
    sumAmounts(
      expenses.slice(6).map((c) => c.total),
      getBaseCurrency(),
    ) ?? Number.NaN;
  const otherLabel = t("mobile.other");
  const slices = top.map((c, i) => ({
    name: c.name,
    pct: Math.round((c.total / grand) * 100),
    // THE SLICES STAY ON THE LADDER — her R3 of 19 September 2026 names this donut among the
    // charts that keep the tone ladder — and never read the dead `categories.color` (#1237).
    color: DONUT_FALLBACK[i % DONUT_FALLBACK.length] || CATEGORY_NEUTRAL,
  }));
  if (restTotal > 0)
    slices.push({
      name: otherLabel,
      pct: Math.round((restTotal / grand) * 100),
      color: CATEGORY_NEUTRAL,
    });
  return slices;
}

function Donut({ slices }: { slices: { name: string; pct: number; color: string }[] }) {
  if (slices.length === 0) return null;
  let acc = 0;
  const grad = slices
    .map((s) => {
      const seg = `${s.color} ${acc}% ${acc + s.pct}%`;
      acc += s.pct;
      return seg;
    })
    .join(", ");
  return (
    <>
      <div className="flex justify-center my-5">
        <div
          className="relative w-[168px] h-[168px] rounded-full"
          style={{ background: `conic-gradient(${grad})` }}
        >
          <div className="absolute inset-[30px] rounded-full bg-bg-surface" />
        </div>
      </div>
      {slices.map((d) => (
        <div
          key={d.name}
          className="flex items-center justify-between py-2.5 border-t border-border-soft"
        >
          <span className="flex items-center gap-2.5 text-[13px] font-medium">
            <span
              className="w-[11px] h-[11px] rounded-[3px]"
              style={{ background: d.color, boxShadow: CATEGORY_MARK_HAIRLINE }}
            />
            {d.name}
          </span>
          <span className="text-[13px] font-semibold text-text-muted tabular-nums">{d.pct}%</span>
        </div>
      ))}
    </>
  );
}

/** A row sizes its own columns, so a longer figure still fits (#2655); at this least width the
 *  ordinary ones stand under each other. 15vw is the 48 px a 320 px phone has for each. */
const MONTH_COLUMNS = "grid-cols-[1fr_repeat(3,minmax(min(3.5rem,15vw),auto))] gap-x-2.5";

function MonthlyChart({
  months,
  labels,
}: {
  months: AnnualMonth[];
  labels: (m: number) => string;
}) {
  /* THE LABELS ARE 13 IN THE CHART'S OWN UNITS (#2655). The drawing is 340 wide and a 360 px phone
     gives it 286, so 10.5 drew 8.8 px in the decorative ink: below the smallest step, at 3.1:1. 13
     draws 10.9 px there, in the ink meant for reading, and `padL` holds the longest axis label. */
  const W = 340,
    H = 198,
    padL = 42,
    padR = 2,
    axisY = 180;
  // A month with no rate has no bar and no point. The running line stops there and does not
  // resume: everything after it is a total that includes a month nobody could measure.
  const incomeK = months.map((m) => (m.income === null ? null : m.income / 1000));
  const expenseK = months.map((m) => (m.expenses === null ? null : m.expenses / 1000));
  let run: number | null = 0;
  const cumK = months.map((m) => {
    if (run === null || m.net === null) return (run = null);
    return (run += m.net / 1000);
  });
  const drawn = cumK.filter((v): v is number => v !== null);
  const maxV = Math.max(
    1,
    ...incomeK.filter((v): v is number => v !== null),
    ...expenseK.filter((v): v is number => v !== null),
    ...drawn.map(Math.abs),
  );
  const minV = Math.min(0, ...drawn);
  const top = niceCeil(maxV);
  const bottom = minV < 0 ? -niceCeil(-minV) : 0;
  const span = top - bottom || 1;
  const y = (v: number) => axisY - ((v - bottom) / span) * (axisY - 14);
  const n = Math.max(months.length, 1);
  const step = (W - padL - padR) / n;
  const cx = (i: number) => padL + step * (i + 0.5);
  const grid = bottom < 0 ? [top, top / 2, 0, bottom] : [top, (top * 2) / 3, top / 3, 0];
  // A small minus below zero: its label would lie over the zero's, and the line itself shows it.
  const named = grid.filter((g) => g >= 0 || y(g) - y(0) >= 14);
  return (
    <svg
      viewBox={`0 0 ${W} ${H + 16}`}
      width="100%"
      height="210"
      className="tabular mt-3.5"
      aria-hidden="true"
    >
      {grid.map((g, i) => (
        <line
          key={i}
          x1={padL}
          y1={y(g)}
          x2={W}
          y2={y(g)}
          className="stroke-border-soft"
          strokeWidth="1"
          strokeDasharray="3 4"
        />
      ))}
      <line x1={padL} y1={y(0)} x2={W} y2={y(0)} className="stroke-border" strokeWidth="1" />
      {named.map((g, i) => (
        <text key={i} x="2" y={y(g) + 4} className="fill-text-muted" fontSize="13" fontWeight="600">
          {formatAxisLabel(
            g * 1000,
            grid.map((tick) => tick * 1000),
          )}
        </text>
      ))}
      {months.map((_, i) => {
        const bw = Math.min(5, step / 4);
        // incomeK/expenseK are months.map(...), parallel to months, so index i is in range.
        // A null is a month that could not be converted: no bar at all, because a bar of height
        // zero is a drawing of the number zero.
        const inc = incomeK[i] ?? null;
        const exp = expenseK[i] ?? null;
        return (
          <g key={i}>
            {inc !== null && (
              <rect
                x={cx(i) - bw - 1}
                y={y(inc)}
                width={bw}
                height={Math.max(y(0) - y(inc), 0)}
                rx="1.5"
                className="fill-income"
              />
            )}
            {exp !== null && (
              <rect
                x={cx(i) + 1}
                y={y(exp)}
                width={bw}
                height={Math.max(y(0) - y(exp), 0)}
                rx="1.5"
                className="fill-expense"
              />
            )}
          </g>
        );
      })}
      <polyline
        points={cumK
          .map((v, i) => (v === null ? null : `${cx(i)},${y(v)}`))
          .filter((pt): pt is string => pt !== null)
          .join(" ")}
        fill="none"
        className="stroke-accent"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {months.map((m, i) => (
        <text
          key={m.month}
          x={cx(i)}
          y={H - 4}
          textAnchor="middle"
          className="fill-text-muted"
          fontSize="13"
          fontWeight="600"
        >
          {/* Twelve names touch at this width: past eight months every other one, back from the last. */}
          {n > 8 && (n - 1 - i) % 2 === 1 ? "" : labels(m.month).slice(0, 3)}
        </text>
      ))}
    </svg>
  );
}

function niceCeil(v: number): number {
  if (v <= 0) return 1;
  const mag = Math.pow(10, Math.floor(Math.log10(v)));
  const norm = v / mag;
  const step = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10;
  return step * mag;
}
