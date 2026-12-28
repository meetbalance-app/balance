"use client";

import { useState } from "react";
import {
  TrendingUp,
  TrendingDown,
  ArrowLeftRight,
  PiggyBank,
  Calendar,
  ShoppingCart,
  Target,
  Wallet,
} from "lucide-react";
import {
  useSafeToSpend,
  useDashboardSummary,
  useBudgetEnvelopes,
  useCategoryName,
  useSavingsGoals,
  useForecast,
  useAccounts,
  useInvestments,
  useFirstWholeMonth,
} from "@/hooks/use-api";
import { useFxReady } from "@/hooks/use-fx-ready";
import { isOverEnvelope } from "@/lib/budget-boundary";
import { isWholeMonth } from "@/lib/ledger-bounds";
import { monthKeyOf } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import { byAmountThenId } from "@/lib/rank";
import { goalVerdict } from "@/lib/goal-verdict";
import { useT } from "@/lib/i18n/context";
import { useAuth } from "@/lib/auth/context";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";
import {
  NOT_MEASURED,
  formatDate,
  formatDecimal,
  formatEur,
  formatMonthLabel,
  formatPercent,
  measuredInk,
  parseIsoDate,
  toIsoDate,
} from "@/lib/utils";
import { GoalRing } from "@/components/dashboard/savings-goals-card";
import { deltaBaselineIsOlder } from "@/components/dashboard/net-worth-breakdown";
import { AmountBehind, AmountUpdated } from "@/components/dashboard/amount-age";
import { CardStale, CardUnconverted } from "@/components/dashboard/card-states";
import { ErrorState } from "@/components/dashboard/error-state";
import { readList, readRecord } from "@/components/mobile/answer-shape";
import { countsToday } from "@/lib/account-counts";
import {
  Card,
  Label,
  Amount,
  Pill,
  Bar,
  Segmented,
  SectionHeader,
  TILES,
} from "@/components/mobile/mobile-ui";
import {
  MobilePeriodPill,
  defaultPeriod,
  resolvePeriod,
} from "@/components/mobile/mobile-period-picker";
import {
  MoneyFlowCard,
  SpendPulseCard,
  IncomeSourcesCard,
  SubscriptionsCard,
  IncomeExpenseTrendCard,
  ForecastCardMobile,
  NetWorthTrendCard,
  CategoryTrendCardMobile,
  InvestmentsCardMobile,
  CurrencyExposureCardMobile,
} from "@/components/mobile/mobile-dashboard-cards";

/**
 * An envelope's ceiling AS THE BOARD STATES IT: carried in plus assigned, sign included — the
 * desktop card's `ceilingOf`, which the phone had floored at zero (#1377). Null when either term
 * was withheld: `null + 100` is 100 in JavaScript, and a withheld opening would otherwise turn into
 * a measured ceiling.
 */
function ceilingOf(e: { opening_balance: number | null; budgeted_amount: number }): number | null {
  return sumAmounts([e.opening_balance, e.budgeted_amount], getBaseCurrency());
}

/** The ISO day before `iso`, read and written in local time. */
function dayBefore(iso: string): string {
  const day = parseIsoDate(iso);
  day.setDate(day.getDate() - 1);
  return toIsoDate(day);
}

function Tile({
  label,
  value,
  valueClass = "",
}: {
  label: string;
  value: string;
  valueClass?: string;
}) {
  return (
    /* The figures of a row share a line, however many lines one label takes: the committed tile's
       ran to five at 360 px and left its figure three lines under the buffer's (#2655). */
    <div className="flex flex-col justify-between bg-bg-tint rounded-[13px] p-3">
      <Label className="!text-[10.5px] mb-1">{label}</Label>
      <Amount className={`block text-[17px] font-medium ${valueClass}`}>{value}</Amount>
    </div>
  );
}

export function MobileDashboard() {
  const t = useT();
  const { status } = useAuth();
  const [hero, setHero] = useState<"spend" | "wealth">("spend");
  const [periodSel, setPeriodSel] = useState(defaultPeriod());
  const period = resolvePeriod(periodSel, t);
  const pf = { from_date: period.from_date, to_date: period.to_date };
  const today = installationToday();

  const stsQuery = useSafeToSpend();
  const sumQuery = useDashboardSummary(pf);
  const { value: sts, failed: stsFailed } = readRecord(stsQuery);
  /* A row its card covers carries an answer, not a bill (#3065): no count names it. */
  const stsBillCount = (sts?.bills ?? []).filter((b) => !b.covered_by_card).length;
  const { value: sum, failed: sumFailed } = readRecord(sumQuery);
  /* THE BOARD'S ROWS (#1255, her ruling of 20 September 2026): every figure with an envelope word
     on it comes from `GET /budgets/envelopes`, as on the desktop card — never from the category
     breakdown filtered on budgeted categories. Spent is net of refunds and folds the whole branch
     under a budgeted category. TODAY'S MONTH, whatever the period picker says (owner, 20 September
     2026): the board's GET makes the month's rows where they are missing, and a row made for an
     earlier month moves that category's running balance — the board only does that for a month
     the reader opened on purpose, so this block asks for no other. The name is looked up by id, as
     the desktop card does. */
  const budgetMonth = monthKeyOf(today);
  const boardQuery = useBudgetEnvelopes(budgetMonth);
  const board = readRecord(boardQuery).value;
  const envelopes = readList(boardQuery, (b) => b.items).rows;
  const catName = useCategoryName();
  const goals = readList(useSavingsGoals()).rows;
  // The forecast card further down reads the same query, so this costs no request.
  const forecastBills = readList(useForecast(), (f) => f.upcoming_recurring).rows;
  const accountsQuery = useAccounts();
  const { rows: accounts, failed: accountsFailed } = readList(accountsQuery);
  const investmentsQuery = useInvestments(false);
  const { rows: investments, failed: investmentsFailed } = readList(investmentsQuery);
  const { missing: fxMissing } = useFxReady(accounts.map((a) => a.currency));
  /* THE DESKTOP CARD'S FLOOR, one screen further along (#1538). Measured on a fresh install whose
     first booking fell on 23 September, with today the 25th: this hero said "On track" and the
     tile under it "Savings rate -109%", from € 75 in and € 157 out over three days of a month.
     The server's rule (`_dashboard_helpers.py`): a month counts only when the earliest booking
     lies on or before its 1st, and the server names that month for the cashflow filter the hero
     counts on (#1744). The pill waits for today's month, `budgetMonth`, to be seen from its 1st,
     whatever the picker says: Safe to spend is about today.
     THE SAVINGS RATE WAITS FOR ITS OWN PERIOD (#1718). It is a figure of the period on the picker,
     and it waited for today's month: a past month the ledger did not see from its 1st got a rate
     from part of a month. It now waits for the month the period ENDS in. For every period that
     ends today that is today's month, as before; waiting for the period's FIRST month instead
     took the rate from Year to date and the last 3 or 12 months on every ledger younger than the
     window — on a new install, a year without a twelve-month rate. */
  const firstWhole = useFirstWholeMonth().data?.cashflow;
  const monthObserved = isWholeMonth(firstWhole, budgetMonth);
  const periodObserved = isWholeMonth(firstWhole, period.to_date);
  /* WHICH PERIOD THE WORDS ARE ABOUT (#1718). "Net this month" and "vs. last month" are true of the
     running month only — the picker's month to date. A period that ended before today has a net
     worth AT ITS END, beside which today's Savings and Investments are figures of another day. */
  const todayIso = toIsoDate(today);
  const runningMonth = period.from_date === `${budgetMonth}-01` && period.to_date === todayIso;
  const periodPast = period.to_date < todayIso;
  /* THE DATE THE CHANGE RUNS FROM, as the server sends it (`net_worth_delta_since`) and as the
     desktop card words it: "vs. last month" for the running month whose baseline is the day before
     it, and "since {date}" for every other case. Without a stand to compare with, the day before
     the period is the date the change would run from. */
  const deltaSince = sum?.net_worth_delta_since ?? null;
  /* AN ENTRY IS NOT GROWTH (#1687): when part of the total was first recorded inside the period,
     the amount stands and "vs. last month" goes, as on the desktop card (`entryNotGrowth`). */
  const deltaLabel =
    runningMonth && !deltaBaselineIsOlder(deltaSince, period.from_date)
      ? t(sum?.entry_in_period === true ? "kpi.afterEntry" : "kpi.vsLastMonth")
      : t("kpi.deltaSince", { date: formatDate(deltaSince ?? dayBefore(period.from_date)) });

  const firstName = (status?.username ?? "").split(/\s+/)[0] || "";
  const hour = new Date().getHours();
  const greet =
    hour < 12 ? "mobile.greetMorning" : hour < 18 ? "mobile.greetAfternoon" : "mobile.greetEvening";

  /* WITHHELD IS NOT ZERO. `?? 0` would print "€ 0" for a figure the server refused to convert,
     and zero is a valid balance — nothing on screen would say anything was missing. `formatEur`
     renders null as the em-dash; the sign tests below need proving instead. */
  const income = sum?.total_income_month ?? null;
  const expenses = sum?.total_expenses_month ?? null;
  const cashflow = sum?.cashflow_month ?? null;
  // A rate needs both ends; a withheld one has no rate rather than a rate of zero. Nor does a
  // period ending in a month the ledger did not see from its 1st (#1538, #1718): the tile keeps
  // its dash.
  const savingsRate =
    periodObserved && income != null && cashflow != null && income > 0
      ? Math.round((cashflow / income) * 100)
      : null;

  // The server's total in the base (#1850), withheld as null; the dash is still true.
  const investedValue = sum?.investments_total ?? null;

  /* THE TWO GATES THE DESKTOP ALREADY HAS, one screen further along — and they are the same
     tests against the same fields, not a phone-shaped approximation of them.

     Measured on a fresh install, 30 August 2026: with an empty database this screen drew NINE
     fabricated zeroes above the fold — "€ 0,00" safe to spend at 40px, "≈ € 0,00/day", buffer
     € 0,00, daily allowance € 0,00, net worth € 0, "+€ 0 vs last month", and income / expenses /
     cashflow at € 0 — with a green **"On track"** pill over the lot, because the server returns a
     real `0.0` and `0 >= 0` is true. The desktop showed a sentence in every one of those places.

     `noAccounts` is `safe-to-spend-card.tsx`'s test verbatim. `bandEmpty` is `kpi-hero.tsx`'s:
     the row COUNT out of the cashflow trace, never `income === 0 && expenses === 0`, because a
     zero is a measurement and this has to distinguish an absence from one. Without a trace there
     is no count at all, so the trace has to exist first. */
  const noAccounts =
    accountsQuery.data !== undefined && !accountsFailed && !accounts.some(countsToday);
  /* A FAILED READ IS NOT A FIRST RUN (#1788). A failed accounts read left the list undefined, so
     `noAccounts` came out true and the hero told the reader their first transactions had yet to
     arrive, with nothing on the screen saying a read had failed. The half on screen says so now,
     for the reads its figures come from. */
  const heroReads = [
    { query: accountsQuery, failed: accountsFailed, held: accounts.length > 0 },
    ...(hero === "spend"
      ? [{ query: stsQuery, failed: stsFailed, held: sts !== undefined }]
      : [{ query: sumQuery, failed: sumFailed, held: sum !== undefined }]),
    ...(hero === "wealth" && !periodPast
      ? [{ query: investmentsQuery, failed: investmentsFailed, held: investments.length > 0 }]
      : []),
  ].filter((read) => read.failed);
  const heroFailed = heroReads.some((read) => !read.held);
  const retryHero = () => {
    for (const { query } of heroReads) void query.refetch();
  };
  const bandRowCount = sum?.cashflow_trace?.steps?.reduce((n, s) => n + (s.count ?? 0), 0);
  const bandEmpty = bandRowCount === 0;

  const stats = [
    {
      label: t("mobile.statIncome"),
      /* ONE formatEur CALL, with the branch INSIDE it rather than around it.
         `check-amount-tabular` follows an amount one hop to its render site and cannot follow an
         expression, so a ternary wrapped around the call hides the figure from the gate — the
         same trap safe-to-spend-card.tsx already records. `formatEur(null)` IS the em-dash
         (utils.ts:77, the same U+2014 as NOT_MEASURED), so nothing on screen changes. */
      value: formatEur(bandEmpty ? null : income, "row"),
      tone: "income" as const,
      icon: TrendingUp,
      sub: period.label,
    },
    {
      label: t("mobile.statExpenses"),
      /* The minus comes from the formatter, not from a template — one call, so the tabular
         gate can see the amount. Measured rather than assumed: the cashflow tile beside this one
         already signs through the formatter and printed "−€ 82" for −81.9 on the fresh instance,
         so this is the same output `−${formatEur(expenses)}` gave. It also settles the withheld
         case: "−—" would put a direction on a figure that has none. */
      value: formatEur(bandEmpty || expenses == null ? null : -expenses, "row"),
      tone: "expense" as const,
      icon: TrendingDown,
      sub: period.label,
    },
    {
      label: t("mobile.statCashflow"),
      // ONE formatEur CALL. The hand-built sign around `Math.abs` produced exactly what the
      // formatter produces on its own — and wrapping it in a ternary hid the amount from
      // check-amount-tabular, which follows a value one hop and cannot follow an expression.
      // `formatEur(null)` is the em-dash, so the withheld case needs no branch either.
      value: bandEmpty ? NOT_MEASURED : formatEur(cashflow, "row"),
      tone: (cashflow != null && cashflow < 0 ? "expense" : "income") as "income" | "expense",
      icon: ArrowLeftRight,
      // The period's own name, as the two tiles beside it carry it, except where "this month" is
      // true (#1718).
      sub: runningMonth ? t("mobile.netThisMonth") : period.label,
    },
    {
      label: t("mobile.statSavingsRate"),
      value: savingsRate != null ? `${savingsRate}%` : NOT_MEASURED,
      tone: "sage" as const,
      icon: PiggyBank,
      sub: t("mobile.ofIncome"),
    },
  ];

  // Budgets: the board's envelopes, the most-spent first. A copy, because `sort` is in place and
  // the array is the query cache's.
  const budgets = [...envelopes]
    // Three are drawn; a tie must not decide which three (#514).
    .sort(
      byAmountThenId(
        (e) => e.spent_amount ?? -Infinity,
        (e) => e.category_id,
      ),
    )
    .slice(0, 3)
    .map((e) => {
      // THE CEILING IS WHAT THE ENVELOPE HAD: carried in plus assigned, the board's own meter —
      // printed with its sign, as the desktop row prints it. Only the meter below floors it: a
      // bar has no width for a negative ceiling.
      const ceiling = ceilingOf(e);
      // Usage RAW for the label's rounding only — the DECISION is the board's: available below
      // zero. Rounding first once put 99.5% over the ceiling and left 100.4% under it — a display
      // concern deciding a money question, in a card whose whole job is to say whether you went
      // past a line. A net figure below zero (more back than out) leaves the meter at 0.
      const usage =
        ceiling == null || e.spent_amount === null
          ? null
          : ceiling > 0
            ? Math.max(0, (e.spent_amount / ceiling) * 100)
            : 0;
      const over = isOverEnvelope(e.available_amount);
      return {
        name: catName(e.category_id, e.category_name),
        pct: usage === null ? null : Math.round(usage),
        // Status, on the handoff's thresholds. These were inverted: over budget rendered in
        // the milder amber and 80-99% — still WITHIN budget — rendered in the expense red.
        // 80 rather than the desktop's 90 is hers, for a small screen.
        tone: (over ? "bud-over" : usage !== null && usage >= 80 ? "bud-near" : "bud-ok") as
          "bud-over" | "bud-near" | "bud-ok",
        value: `${formatEur(e.spent_amount, "row")} / ${formatEur(ceiling, "row")}`,
        over,
      };
    });
  // The board's own Spent total (net, the branch, withheld as null when a rate is missing —
  // `formatEur` prints the dash) and the ceilings summed over the rows AS THE BOARD STATES THEM,
  // sign included, as the desktop card sums them (#1377). Flooring each at zero made an envelope
  // taken below zero count as nothing here and as a negative there, and the two corners the help
  // calls "the same two totals" disagreed. Withheld the moment one term is.
  const ceilings = envelopes.map(ceilingOf);
  const totalBudget = sumAmounts(ceilings, getBaseCurrency());
  const totalSpent = board?.total_spent ?? null;

  /* THE FORECAST'S LIST, AT THE FORECAST'S PRICE (#1717), as the desktop's Recurring card reads it.
     This took the recurring set and priced each bill `last ?? average`, so a bill averaging 50 whose
     last charge was 45 read 45 here and 50 there, and it listed a bill due next month. The forecast's
     `upcoming_recurring` is priced by `projected_bill` and holds what `bills_due` says is
     still owed — no lower bound, a bill stays until the bank books it (#1639) — and this month's end
     is the desktop's upper one. */
  const monthEnd = toIsoDate(new Date(today.getFullYear(), today.getMonth() + 1, 0));
  const upcoming = forecastBills
    .filter((p) => p.expected_date <= monthEnd)
    .sort((a, b) => a.expected_date.localeCompare(b.expected_date))
    .slice(0, 3);
  /* A BILL WITHOUT A CONVERTIBLE AMOUNT IS NOT € 0 (#1349): its row prints the dash, and the
     total over the rows is unknown the moment one of them is. */
  const upcomingAmounts = upcoming.map((p) => p.amount);
  const upcomingTotal = sumAmounts(
    upcomingAmounts.map((a) => (a == null ? null : Math.abs(a))),
    getBaseCurrency(),
  );
  /* `formatDate`, which adds the year exactly when the date is not in the current year (R13).
     This never added one, so an upcoming payment in January read the same as one last January.
     It already holds an ISO string, so there is nothing to convert. */
  const fmtDay = (iso: string) => formatDate(iso);

  return (
    <div className="flex flex-col gap-3.5">
      {/* greeting + period */}
      <div className="flex items-end justify-between">
        <div>
          <div className="text-[11.5px] font-semibold text-text-muted mb-0.5">
            {t(greet, { name: firstName })}
          </div>
          <div className="font-display text-[23px] leading-none">{t("mobile.dashTitle")}</div>
        </div>
        <MobilePeriodPill sel={periodSel} onChange={setPeriodSel} />
      </div>

      {/* hero */}
      <Card className="p-[18px] pb-[22px]">
        <Segmented
          className="mb-5 w-full [&>button]:flex-1"
          value={hero}
          onChange={setHero}
          options={[
            { value: "spend", label: t("mobile.heroSpend") },
            { value: "wealth", label: t("mobile.heroWealth") },
          ]}
        />
        {/* As on the desktop card: figures a failed refresh kept say when they were last true (#2087),
            and a dash for want of a rate names the currency. */}
        {!heroFailed && heroReads.length > 0 && (
          <CardStale
            className="mb-3"
            lastSuccessAt={Math.min(...heroReads.map((read) => read.query.dataUpdatedAt))}
            onRetry={retryHero}
          />
        )}
        {!heroFailed && <CardUnconverted className="mb-3" codes={fxMissing} />}
        {heroFailed ? (
          <>
            <Label>{t(hero === "spend" ? "safeToSpend.title" : "kpi.netWorth")}</Label>
            <ErrorState className="mt-2" onRetry={retryHero} />
          </>
        ) : hero === "spend" && noAccounts ? (
          /* NOTHING CONNECTED YET — the desktop card's own empty state, same sentence, same key.
             Without this the whole hero was a measured € 0,00 in 40px with three more zeros under
             it and a green "On track" pill on top. There is no action here for the same reason the
             desktop has none: the reader cannot hurry this along from the dashboard. */
          <>
            <Label>{t("safeToSpend.title")}</Label>
            <div className="mt-2 text-[11.5px] leading-[1.5] text-text-secondary">
              {t("safeToSpend.emptyLine")}
            </div>
          </>
        ) : hero === "wealth" && noAccounts ? (
          <>
            <Label>{t("kpi.netWorth")}</Label>
            <div className="mt-2 text-[11.5px] leading-[1.5] text-text-secondary">
              {t("kpi.emptyLine")}
            </div>
          </>
        ) : hero === "spend" ? (
          <>
            <div className="flex items-center justify-between">
              <Label>{t("safeToSpend.title")}</Label>
              {/* NO MONTH SEEN FROM ITS 1ST, NO PILL (#1538), in either direction: "Short" is the
                  same claim about the month as "On track", with the other sign. NOR WITHOUT A
                  FIGURE (#2011): a withheld or loading one has no sign, and read as "Short". */}
              {monthObserved &&
                sts?.safe_to_spend != null &&
                (sts.safe_to_spend >= 0 ? (
                  <Pill tone="sage">
                    <span className="w-1.5 h-1.5 rounded-full bg-accent" />
                    {t("mobile.onTrack")}
                  </Pill>
                ) : (
                  <Pill tone="expense">
                    <TrendingDown size={11} strokeWidth={2.4} />
                    {t("mobile.short")}
                  </Pill>
                ))}
            </div>
            <Amount className="block text-[40px] leading-[1.05] tracking-[-0.02em] mt-2 mb-1 font-medium">
              {formatEur(sts?.safe_to_spend ?? null, "exact")}
            </Amount>
            <div className="text-[11.5px] text-text-secondary">
              {/* per_day is safe-to-spend ÷ remaining days, so it reads like an average — but it
                  is the daily face of that same exact answer, and it shares a column with the
                  buffer and committed tiles below, so it keeps its cents. */}
              ≈{" "}
              <strong className="font-semibold text-text-primary tabular-nums">
                {formatEur(sts?.per_day ?? null, "exact")}
              </strong>
              {t("mobile.perDaySuffix")}
              {sts?.remaining_days != null &&
                ` · ${
                  sts.remaining_days === 1
                    ? t("safeToSpend.dayLeftOne")
                    : t("mobile.daysLeft", { days: sts.remaining_days })
                }`}
            </div>
            <div className="mt-1 text-[11.5px] text-text-muted">
              <AmountUpdated accounts={accountsQuery.data} />
              <AmountBehind accounts={accountsQuery.data} />
            </div>
            <div className={`${TILES[2]} mt-4`}>
              <Tile
                label={t("safeToSpend.buffer")}
                value={formatEur(sts?.buffer ?? null, "exact")}
              />
              {/* NOT DRAWN WHEN THERE IS NOTHING TO COMMIT (#463). With no recurring charges
                this read "Committed to 0 recurring charges" over "€ 0,00" — a measurement of an
                absence. The desktop wraps the same metric in `bills.length > 0` and leaves the line
                out entirely; the phone shell copied the metric and not the gate. */}
              {(stsBillCount > 0 || (sts?.cards?.length ?? 0) > 0) && (
                <Tile
                  /* `?? 0` TWICE, so a withheld bill total printed "€ 0,00" here unconditionally —
                 the phone had no `bills.length` gate to hide it behind, which made this the one
                 place the fabricated zero was always on screen. The comment sits ABOVE the props:
                 between the tag and `value=` it pushed `<Tile` outside the tabular gate's 6-line
                 window, so the gate could no longer tell which component renders the amount. */
                  /* The count, and the same list the amount is the sum of. This key grew a `{count}`
                   when the desktop footer started naming what it is committed TO, and the phone
                   kept calling it without one — which printed "{COUNT}" on the tile in every
                   language. Found by rendering the phone, not by reading the diff.
                   THE CARDS ARE IN IT (#1883, her answer of 1 October 2026): Buffer − Committed is
                   the figure at the top on every surface, and the server subtracts the cards. */
                  label={
                    (sts?.cards?.length ?? 0) === 0
                      ? t("safeToSpend.committed", { count: stsBillCount })
                      : stsBillCount === 0
                        ? t("safeToSpend.committedCards")
                        : t("safeToSpend.committedWithCards", { count: stsBillCount })
                  }
                  value={formatEur(
                    sts == null || sts.upcoming_bills == null || sts.card_balances_due == null
                      ? null
                      : sts.upcoming_bills + sts.card_balances_due > 0
                        ? -(sts.upcoming_bills + sts.card_balances_due)
                        : 0,
                    "exact",
                  )}
                  valueClass="text-expense"
                />
              )}
              <Tile
                label={t("safeToSpend.dailyAllowance")}
                value={formatEur(sts?.per_day ?? null, "exact")}
              />
              <Tile
                label={t("safeToSpend.runwayLabel")}
                value={
                  sts?.runway_months != null
                    ? `${formatDecimal(sts.runway_months)} ${t("common.monthsShort")}`
                    : "—"
                }
              />
            </div>
          </>
        ) : (
          <>
            <div className="flex items-center justify-between">
              <Label>{t("kpi.netWorth")}</Label>
              {/* AN ENTRY IS NOT GROWTH — the same condition the desktop card carries, which this
                  shell never read. The backend has sent the flag since the house case; the phone
                  printed the percentage through it anyway, so the one surface a reader checks
                  most often was the one still claiming +1.230%. The AMOUNT below stands: the
                  total really did move by that much. Only the ratio goes, because a ratio against
                  a total that gained a member is not a rate of growth. */}
              {sum?.net_worth_delta_pct != null && sum.entry_in_period !== true && (
                <Pill tone={sum.net_worth_delta_pct < 0 ? "expense" : "income"}>
                  {sum.net_worth_delta_pct < 0 ? (
                    <TrendingDown size={11} strokeWidth={2.4} />
                  ) : (
                    <TrendingUp size={11} strokeWidth={2.4} />
                  )}
                  {formatPercent(Math.abs(sum.net_worth_delta_pct))}
                </Pill>
              )}
            </div>
            <Amount className="block text-[40px] leading-[1.05] tracking-[-0.02em] mt-2 mb-1 font-medium">
              {formatEur(sum?.net_worth ?? null, "sum")}
            </Amount>
            {/* A WITHHELD CHANGE HAS NO DIRECTION (#1581, #1458): no sign before its dash, and
                F13's muted ink rather than the income ink that `null < 0` fell through to.
                NO LINE FOR A CHANGE OF NOUGHT (#1687), the desktop card's `delta !== 0`: the phone
                printed "+€ 0 vs. last month" where the desktop says nothing. */}
            {sum?.net_worth_delta_month !== 0 && (
              <div
                className={`text-[11.5px] tabular ${measuredInk(sum?.net_worth_delta_month, sum?.net_worth_delta_month != null && sum.net_worth_delta_month < 0 ? "text-expense" : "text-income")}`}
              >
                {sum?.net_worth_delta_month != null && (sum.net_worth_delta_month < 0 ? "−" : "+")}
                {formatEur(
                  sum?.net_worth_delta_month == null ? null : Math.abs(sum.net_worth_delta_month),
                  "row",
                )}{" "}
                {deltaLabel}
              </div>
            )}
            {/* NOT BESIDE A NET WORTH OF ANOTHER DAY (#1718). Both tiles are today's: the savings
                walk and the holdings' value carry no date, and no field on the summary carries
                them for a past day. A period that ended before today drops them, as the desktop
                drops its legs for a past headline. */}
            {!periodPast && (
              <div className={`${TILES[2]} mt-4`}>
                {/* Both tiles are rollups — savings folds every savings account to the base, investments
                  every holding — so neither carries cents, and they read alike on one line. */}
                {/* THE FIGURE THE SERVER PUBLISHED, not a second sum of the same rows (#262). This
                  tile filtered `useAccounts()` on the savings kind and folded it with `sumToEur`,
                  while `accounts_balance_savings` — from the same `account_balances` walk the
                  net-worth trace's `sum_accounts` step is built from — arrived on every response
                  and was read by nothing. Measured before the repair: with the server publishing
                  1.234,50 AND with it publishing null, this tile printed €0 either way. A
                  confident zero about someone's savings, including where the server withheld the
                  figure on purpose. Null stays null; `formatEur` prints the dash. */}
                <Tile
                  label={t("mobile.heroSavings")}
                  value={formatEur(sum?.accounts_balance_savings ?? null, "sum")}
                />
                <Tile label={t("mobile.heroInvestments")} value={formatEur(investedValue, "sum")} />
              </div>
            )}
          </>
        )}
      </Card>

      {/* stat tiles */}
      <div className="grid grid-cols-2 gap-2.5">
        {stats.map((s) => (
          <Card key={s.label} className="p-3.5">
            <span
              className={`w-8 h-8 rounded-[9px] flex items-center justify-center mb-2.5 ${s.tone === "income" ? "bg-income-soft text-income" : s.tone === "expense" ? "bg-expense-soft text-expense" : "bg-accent-soft text-accent"}`}
            >
              <s.icon size={15} strokeWidth={2} />
            </span>
            <Label className="!text-[10.5px]">{s.label}</Label>
            <Amount
              className={`block text-[23px] font-medium mt-0.5 ${s.tone === "income" ? "text-income" : s.tone === "expense" ? "text-expense" : "text-accent"}`}
            >
              {s.value}
            </Amount>
            <div className="text-[11.5px] text-text-muted mt-0.5 capitalize">{s.sub}</div>
          </Card>
        ))}
      </div>

      {/* money flow */}
      <MoneyFlowCard period={period} />

      {/* budgets */}
      {budgets.length > 0 && (
        <Card className="p-5">
          <SectionHeader
            icon={ShoppingCart}
            title={t("budget.title")}
            /* THE BOARD'S MONTH, not the period's label: a year on the picker still shows one
               month of envelopes, and the block says which. */
            sub={formatMonthLabel(budgetMonth)}
            /* THE DESKTOP'S ANSWER RULE (#1377): spent "of" a ceiling total with a width. A
               withheld total, or one with nothing above zero, has nothing to be "of", and the large
               card leaves its answer out for the same board — so the corner lapses here too. */
            right={
              totalBudget != null && totalBudget > 0 ? (
                <span className="tabular text-[13px] text-text-muted">
                  <strong
                    className="text-text-primary"
                    data-testid="mobile-budget-spent"
                    data-value={totalSpent ?? undefined}
                  >
                    {formatEur(totalSpent, "row")}
                  </strong>{" "}
                  /{" "}
                  <span
                    data-testid="mobile-budget-total"
                    data-value={totalBudget}
                    className="tabular-nums"
                  >
                    {formatEur(totalBudget, "row")}
                  </span>
                </span>
              ) : null
            }
          />
          <div className="mt-4 flex flex-col gap-3">
            {budgets.map((b) => (
              <div key={b.name}>
                <div className="flex items-center justify-between gap-3 mb-1.5">
                  <span className="flex items-center gap-2 text-[13px] font-semibold min-w-0">
                    <Wallet size={16} strokeWidth={1.8} className="shrink-0 text-text-muted" />
                    {/* The pill takes its own line where it does not fit beside the amount (#2655). */}
                    <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 [overflow-wrap:anywhere]">
                      {b.name}
                      {b.over && <Pill tone="expense">{t("budget.statusOver")}</Pill>}
                    </span>
                  </span>
                  <Amount className="text-[13px] text-text-muted">{b.value}</Amount>
                </div>
                {b.pct !== null && <Bar pct={b.pct} tone={b.tone} />}
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* spend pulse */}
      <SpendPulseCard period={period} />

      {/* income sources */}
      <IncomeSourcesCard period={period} />

      {/* income vs expenses (12m) */}
      <IncomeExpenseTrendCard />

      {/* forecast */}
      <ForecastCardMobile />

      {/* savings goals */}
      {goals.length > 0 && (
        <Card className="px-[18px] py-2">
          <SectionHeader
            icon={Target}
            title={t("savingsGoals.title")}
            className="py-3"
            right={<span className="text-[11.5px] text-text-muted">{goals.length}</span>}
          />
          {goals.slice(0, 3).map((g) => (
            <div
              key={g.account_id}
              className="flex items-center gap-3.5 py-2.5 border-t border-border-soft"
            >
              {/* THE SAME RING as the desktop, at her phone size. This was a second component
                with its own track, its own fill and its own sizes — a different object wearing
                the same name, so the one card that exists on both surfaces drew two different
                rings. And its `tone` made PACE the arc's colour: a red/green verdict in the one
                element R1 says carries one statement, where her ramp turns with the figure
                itself. The word on the row already says whether you are on schedule. */}
              <GoalRing
                pct={g.progress == null ? null : Math.round(g.progress * 100)}
                size={44}
                showPct={false}
              />
              <div className="flex-1 min-w-0">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-[13px] truncate">{g.name}</span>
                  {/* THREE STATES, NOT TWO — the same fix the large screen got (#457), and this
                      side was wrong in the opposite direction. `on_track` is `true | false | null`,
                      and null means the pace could not be measured: the rate comes from positive
                      balance-adjustment rows, which a SYNCED savings account never writes however
                      much money lands in it. `g.on_track ? … : behind` sent that null down the
                      pessimistic branch, so a goal nobody could measure was told it was behind —
                      while the same goal read "On track" on a desktop, off the same field. Two
                      two-branch tests over a three-valued answer, disagreeing with each other.
                      A dash is what every withheld figure in this app shows. */}
                  {/* FOUR STATES, NOT THREE (#533). `on_track` cannot say "finished", and the
                      backend sets it true the moment the balance reaches the target — so a
                      completed goal read "On track" beside a full ring. The order lives in
                      `goalVerdict`, because the order IS the rule: completion first. */}
                  <span
                    className={`text-[11.5px] font-semibold ${
                      {
                        reached: "text-income",
                        "on-track": "text-income",
                        behind: "text-warn",
                        unknown: "text-text-muted",
                      }[goalVerdict(g.progress, g.on_track)]
                    }`}
                    aria-label={
                      goalVerdict(g.progress, g.on_track) === "unknown"
                        ? t("common.noData")
                        : undefined
                    }
                  >
                    {
                      {
                        reached: t("savingsGoals.reached"),
                        "on-track": t("mobile.onSchedule"),
                        behind: t("mobile.behind"),
                        unknown: "\u2014",
                      }[goalVerdict(g.progress, g.on_track)]
                    }
                  </span>
                </div>
                {/* A balance the server withheld is the dash over its goal, not € 0 (#1581). */}
                <Amount className="block text-[11.5px] text-text-muted mt-0.5">
                  {formatEur(g.current_balance, "row")} / {formatEur(g.goal ?? 0, "row")}
                </Amount>
              </div>
            </div>
          ))}
        </Card>
      )}

      {/* subscriptions & fixed costs */}
      <SubscriptionsCard />

      {/* net worth trend */}
      <NetWorthTrendCard />

      {/* category trend */}
      <CategoryTrendCardMobile />

      {/* upcoming payments */}
      {upcoming.length > 0 && (
        <Card className="p-5">
          <SectionHeader
            icon={Calendar}
            title={t("mobile.upcomingTitle")}
            sub={t("mobile.upcomingSub", {
              amount: formatEur(upcomingTotal, "row"),
              count: upcoming.length,
            })}
          />
          <div className="mt-2">
            {upcoming.map((u, i) => (
              <div
                key={`${u.expected_date}:${u.label}:${i}`}
                className="flex items-center justify-between gap-3 py-2.5 border-t border-border-soft first:border-t-0"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span className="w-2 h-2 shrink-0 rounded-full bg-expense" />
                  <div className="min-w-0">
                    <div className="font-semibold text-[13px] [overflow-wrap:anywhere]">
                      {u.label}
                    </div>
                    <div className="text-[11.5px] text-text-muted">{fmtDay(u.expected_date)}</div>
                  </div>
                </div>
                <Amount className="text-[13px] font-medium text-expense">
                  {upcomingAmounts[i] == null ? (
                    formatEur(null, "row")
                  ) : (
                    <>−{formatEur(Math.abs(upcomingAmounts[i]), "row")}</>
                  )}
                </Amount>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* investments */}
      <InvestmentsCardMobile />

      {/* currency exposure (hidden when single-currency) */}
      <CurrencyExposureCardMobile />
    </div>
  );
}
