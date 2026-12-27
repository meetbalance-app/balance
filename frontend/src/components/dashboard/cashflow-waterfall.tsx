"use client";

import { memo, useMemo } from "react";
import { ArrowLeftRight } from "lucide-react";
import { useDashboardSummary, useCategoryBreakdownFull } from "@/hooks/queries/dashboard";
import { useCategoryName } from "@/hooks/queries/categories";
import { displayCategoryName } from "@/lib/category-name";
import { formatEur, cn } from "@/lib/utils";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";
import { useT } from "@/lib/i18n/context";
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
import type { CategoryBreakdown, DashboardPeriodFilter } from "@/lib/types";
import { categoryMarkColor, categoryStemColor } from "@/lib/category-family";
import { CATEGORY_MARK_HAIRLINE } from "@/components/ui/category-mark";

interface CashflowWaterfallProps {
  period: DashboardPeriodFilter;
  periodLabel: string;
}

interface Bar {
  key: string;
  label: string;
  start: number;
  end: number;
  value: number;
  isReserve?: boolean;
  /** The CSS colour of the post's family (her zending of 14 September 2026); absent on a bar
   *  that is not a category post — income, the reserve. */
  mark?: string;
}

/**
 * The cascade is MONOTONE, and that is a decision rather than an omission.
 *
 * Colour on this card answers one question — was this paid out of income or out of savings — and
 * it answers it INSIDE each bar, as the dark portion. Painting the bars in the categorical ladder
 * as well would put two unrelated meanings on one channel: the reader would have to know that the
 * hue means "Groceries" while the shade within it means "your own money". The names already carry
 * the identity, one column each.
 */
const FILL_STEP = "rgb(var(--h2))"; // a post, the part that came out of savings
const FILL_PAID = "rgb(var(--h5))"; // the part income still covered — the dark head of each bar
const FILL_HAIR = "inset 0 0 0 1px rgb(var(--h4))";
/** The reserve bar is not an expense but a TOP-UP, and the difference is texture, not another tint. */
const HATCH = "repeating-linear-gradient(-45deg,rgb(var(--h4)) 0 1px,transparent 1px 4px)";

/** Her plot band. The 58px in the standalone L-study was a narrower card; the dashboard is 92. */
const BAND = 92;
/**
 * THE TALLEST STEM IS 88%, NOT 100 — and the 3 percent she shaved off is not taste.
 *
 * The 8px income strip lives INSIDE this band (8 strip + 7 gap + 77 stems = 92), and each stem
 * carries an 8px head that sits 4px ABOVE its own top. At 91% the tallest head would push into
 * the strip; at 88% it clears it. Her note says it in one line: "de grootste steel staat daarom
 * op 88% en niet op 91%", and the reason is that Geldstroom and Uitgavenpatroon have to measure
 * exactly the same height — put the strip above the band instead and this card grows a row.
 */
const STEM_MAX = 88;

/**
 * SEVEN NAMED POSTS before anything folds — her v4.21, and this is a real change, not a redraw.
 *
 * The cascade showed top 5 plus an "Other" roll-up while the drawer underneath listed seven named
 * posts: two stories in one card. Now they are the same list.
 *
 * NOTE FOR THE PROTECTED PATH: this constant decides WHICH amounts the roll-up sums, so it is
 * arithmetic and not geometry. Nothing about how a sum is COMPUTED changes.
 */
const NAMED_POSTS = 7;

/**
 * R34 — THE ROLL-UP MAY NEVER BE THE TALLEST BAR. Her v4.24, and its second half is the rule.
 *
 * We reported that on this data the tallest stem was a nameless bucket, and she took the threshold
 * question apart rather than answering it: eight is our number and her ten was calibrated on the
 * cascade she herself removed in v4.21 — "I was defending a measure that belonged to a drawing
 * that no longer exists". But the number was never the fault.
 *
 * Geldstroom is the one card whose ANSWER IS A NAME; `kaarten.json` says so itself. With "Other"
 * on top the answer reads "Other", which is not a name but the absence of one — and at forty
 * categories the tail overtakes the head at EVERY threshold, so moving the number only moves the
 * problem. So the bucket opens one post further whenever it would be the tallest, until a named
 * post leads again. It stops at twelve: past that the card is full and it is the categories that
 * are the problem, not the graph.
 *
 * `Ongecategoriseerd` IS NOT A BUCKET and needs no exception here — it reaches this list as an
 * ordinary post and folds like one. Her distinction is what it SAYS when it leads: "Uncategorized"
 * on top means "go and sort this", which is a usable answer, where "Other" on top means the card
 * could not summarise your spending.
 */
const MAX_COLUMNS = 12;

export const CashflowWaterfall = memo(function CashflowWaterfall({
  period,
  periodLabel,
}: CashflowWaterfallProps) {
  const t = useT();
  /* A RESOLVER, so only this line stands here: `useCategoryName` returns a function and the call
     itself happens inside the model memo below, once per category. */
  const catName = useCategoryName();
  const {
    data: summary,
    isFetching: sFetching,
    isError: sError,
    refetch: refetchSummary,
    dataUpdatedAt: sUpdatedAt,
  } = useDashboardSummary(period);
  const {
    data: categories,
    isFetching: cFetching,
    isError: cError,
    refetch: refetchCats,
    dataUpdatedAt: cUpdatedAt,
  } = useCategoryBreakdownFull(period);

  const model = useMemo(() => {
    const base = categories?.base_currency ?? getBaseCurrency();
    // Withheld is not zero: an income the server refused to convert would draw a waterfall
    // starting from nothing, and every bar below it would be a share of a number that is not
    // there. The card's own empty state is the honest answer.
    const income = summary?.total_income_month ?? null;

    // Expense breakdown (same cashflow scoping as income, so the bars and the
    // header income → expenses = net all reconcile). Largest N kept; the rest
    // fold into a single "Other categories" bar.
    let cats = (categories?.items ?? [])
      .filter(
        (c): c is CategoryBreakdown & { total: number } =>
          c.total !== null && c.total > 0 && c.category_id !== "cat_uncategorized",
      )
      /* THE NAME IS LOOKED UP BY ID. `category_name` is the DATABASE name — English on every
         install — so a Dutch reader met "Groceries" on the axis of a card titled "Geldstroom".
         And when the category row is gone the endpoint hands over the ID itself as the name,
         which is not a name at all. */
      .map((c) => ({
        label: displayCategoryName(catName(c.category_id, c.category_name), t),
        amount: c.total,
        /* THE FAMILY, resolved here because this is the last line that still holds the id: a
           child takes its parent's colour, and `parent_id` rides on every breakdown item. */
        mark: categoryMarkColor({ id: c.category_id, parent_id: c.parent_id }),
      }))
      .sort((a, b) => b.amount - a.amount);
    // (the fold happens below, AFTER Uncategorized joins the list)
    // Explicit Uncategorized bar (added after the fold so it is never collapsed into "Other") so
    // the cascade reconciles to the KPI Expenses: net = total_income_month − total_expenses_month.
    // ONE BAR (#2011): `uncategorized_total` holds the spending with no category AND the row filed
    // under Uncategorized, so that row is left out above and drawn through this one.
    const uncategorized = categories?.uncategorized_total ?? null;
    if (uncategorized !== null && uncategorized > 0.005) {
      cats.push({
        label: t("categoryNames.cat_uncategorized"),
        amount: uncategorized,
        mark: categoryMarkColor({ id: "cat_uncategorized" }),
      });
    }
    /**
     * SORT AGAIN, because the push above just broke the sort three lines up — and this was not
     * only untidy, it decided what the card SAYS.
     *
     * Found while building her stem shape: the tallest stem was standing last. `cats` is sorted
     * descending, then Uncategorized is appended to the end and, at seven posts or fewer, the
     * fold never re-sorts. So a month whose largest post is Uncategorized drew it last.
     *
     * Two things ride on that order and neither is cosmetic. The income allocation walks the bars
     * in order and hands each post what is left, so a post pushed to the end is the one most
     * likely to be marked "this came out of savings" — for no reason but where it was pushed. And
     * `crossing`, the post the card NAMES as its answer, is the first one whose step lands below
     * the line while walking that same order. The headline could name the wrong post.
     *
     * Sorting here is what the code already meant to do; it simply did it one line too early.
     */
    cats.sort((a, b) => b.amount - a.amount);

    // THE FOLD, and it has to come last. Uncategorized used to be appended AFTER folding, so a
    // month with seven posts plus an uncategorized bar produced nine columns. It is a post like
    // any other; it folds like one.
    if (cats.length > NAMED_POSTS) {
      cats.sort((a, b) => b.amount - a.amount);
      /* R34's second half, as a loop rather than a threshold. The list is sorted, so the largest
         named post is always `cats[0]` and the bucket only SHRINKS as `named` grows — one pass
         settles it. The bound is on COLUMNS, not on named posts: `named + 1` counts the bucket. */
      let named = NAMED_POSTS;
      const bucketFrom = (n: number) =>
        sumAmounts(
          cats.slice(n).map((c) => c.amount),
          base,
        ) ?? Number.NaN;
      while (named + 1 < MAX_COLUMNS && bucketFrom(named) > (cats[0]?.amount ?? 0)) {
        named += 1;
      }
      const shown = cats.slice(0, named);
      const bucket = bucketFrom(named);
      if (bucket > 0) {
        shown.push({
          label: t("moneyFlow.otherCategories"),
          amount: bucket,
          mark: categoryMarkColor(null),
        });
      }
      /* AND SORT AGAIN, because the bucket is pushed onto the end and the end is not where it
         belongs. This is not tidiness: the income allocation walks these posts in order and hands
         each one what is left, and `crossing` — the post the card NAMES — is the first to land
         below the line while walking that same order. A post's place in this array decides what
         the card says about it. */
      cats = shown.sort((a, b) => b.amount - a.amount);
    }

    // total_spend is the authoritative full expenses (= DashboardSummary.total_expenses_month);
    // the bars above sum to it, so net ties out to the KPI cashflow; withheld if one post is.
    const totalExpense =
      categories?.total_spend === null ||
      uncategorized === null ||
      (categories?.items ?? []).some((c) => c.total === null)
        ? null
        : (categories?.total_spend ??
          sumAmounts(
            cats.map((c) => c.amount),
            base,
          ));
    if (income === null || totalExpense === null) {
      // Nothing below this line can be built without it: every bar is a share of income and the
      // crossing point is where income runs out. The card falls to the state it already has for
      // "no answer" rather than drawing a shape around a zero.
      return {
        income: null,
        totalExpense,
        net: null,
        coveredPct: 0,
        barFilledPct: 0,
        isSurplus: false,
        bars: [],
        crossing: null,
      };
    }
    // < 0 means a shortfall drawn from savings; in minor units of the base (#1850).
    const net = sumAmounts([income, -totalExpense], base) ?? Number.NaN;
    const coveredPct = totalExpense > 0 ? Math.round((income / totalExpense) * 100) : 0;
    /* THE BAR'S TRACK IS max(income, costs), NOT ALWAYS COSTS — her v4.29, and the defect it
       repairs is a bar that stopped saying anything. `income / costs` saturates trivially at 100%
       the moment a month ends in the black, so a surplus drew a full bar: true, and mute.

       On a DEFICIT this is identical to what it was — min/max is income/costs there, to the digit
       — so nothing about the ordinary month moves. On a SURPLUS the track becomes income and the
       filled part becomes costs, so the empty track is the part of the income that was not spent.

       A SECOND FIGURE RATHER THAN A REDEFINED ONE. `coveredPct` above stays what it was, because
       it is read by a SENTENCE ("je inkomen dekte {pct}% van de maand") and not only by this bar.
       One number answering two questions is how a figure quietly changes meaning. */
    const barTrack = Math.max(income, totalExpense);
    const barFilledPct = barTrack > 0 ? (Math.min(income, totalExpense) / barTrack) * 100 : 0;
    // Which side the track is on decides whether the REST is hatched (savings paid it) or empty
    // (income simply went unspent). `>` and not `>=`: a month that lands exactly level has no
    // unspent income to show and keeps the deficit drawing.
    const isSurplus = income > totalExpense;

    const bars: Bar[] = [];
    bars.push({
      key: "income",
      label: t("moneyFlow.income"),
      start: 0,
      end: income,
      value: income,
    });
    let run = income;
    for (const c of cats) {
      const next = sumAmounts([run, -c.amount], base) ?? Number.NaN;
      bars.push({
        key: "cat-" + c.label,
        label: c.label,
        start: run,
        end: next,
        value: -c.amount,
        mark: c.mark,
      });
      run = next;
    }
    if (net < 0) {
      bars.push({
        key: "__reserve",
        /* NO LABEL, ON PURPOSE — and the empty string is the point rather than an oversight.
           This bar is never drawn: every reader of `bars` filters `isReserve` out, so its label
           reached no screen. It nevertheless said "uit spaargeld", which is the same untrue
           attribution the three sentences on this card carried until 30 August 2026 — the card
           reads the sign of `income − expenses` and never consults `accounts_balance_savings`,
           which the very same response already holds. The other three were rewritten to stop
           claiming a source; this one was DELETED instead, because a false sentence nobody can
           see is worse than none: it looks finished, so whoever draws this bar one day inherits
           it without noticing. Blank fails visibly. If the bar has to appear, the sentence gets
           written then — against a card that actually looks. */
        label: "",
        start: 0,
        end: net,
        value: -net,
        isReserve: true,
      });
    }

    // WHERE THE INCOME RAN OUT — the card's answer, and a NAME rather than an amount: the
    // cashflow figure is already in the KPI band two rows up, so repeating it here would be the
    // same number twice. Walking the cascade down from income, this is the first post whose
    // step crosses the waterline; everything before it was paid out of income, everything from
    // it on came out of savings.
    const crossing = bars.find((b) => !b.isReserve && b.value < 0 && b.end < 0) ?? null;
    return { income, totalExpense, net, coveredPct, barFilledPct, isSurplus, bars, crossing };
  }, [summary, categories, t, catName]);

  const isError = sError || cError;
  const { income, totalExpense, net, coveredPct, barFilledPct, isSurplus, bars, crossing } = model;

  // "Has an answer" is not the same as "has figures": a period that genuinely holds nothing has
  // answered, and must reach the empty state rather than sit under a skeleton forever.
  const hasAnswer = summary !== undefined && categories !== undefined;
  // A withheld income is not a figure to draw: `hasFigures` gates the whole shape, so the
  // card falls to the state it already has rather than drawing bars around an absence.
  const hasFigures =
    hasAnswer && income !== null && totalExpense !== null && (income > 0 || totalExpense > 0);
  // `isFetching`, not `isLoading`: TanStack sets `isLoading` only while there is no data at all,
  // so a REFRESH over existing figures would never reach the gate and the 60% dim could not
  // happen. `isFetching` covers both, and the gate itself splits first fill from refresh.
  const { skeleton, dimmed } = useSkeletonGate(sFetching || cFetching, hasAnswer);

  // A failed refresh that left figures on screen keeps them, with the line saying when (#2087).
  const { errored, showStale } = useStaleFallback(isError, hasFigures);
  const { open: drawerOpen, toggle: toggleDrawer } = useCardDrawer("cashflow");
  /* The trigger has to NAME what it opens: `aria-expanded` alone tells a screen-reader user
     THAT something opened and never WHAT, so the announcement stops at "expanded" and the
     panel it refers to cannot be reached from there. A literal id, not `useId()` — the
     drawer key is already unique per card and there is exactly one of each on the board. */
  const drawerId = "cashflow-drawer";
  // Two queries back this card, so the honest "last worked" is the OLDER of the two — the cascade
  // only reconciles when both are fresh. A query that never succeeded reports 0, which drops the
  // line rather than dating the card off the other half.
  const lastSuccessAt = Math.min(sUpdatedAt, cUpdatedAt);

  // --- her ladder: a 58px band, rungs that touch, and a floor under the smallest ------------
  //
  // This is laid out in CSS rather than in a viewBox because every measurement here is in REAL
  // pixels — 58px of band, a 4px floor, a 1px hairline. A viewBox scales all three with the card
  // width, so the floor that holds at 496px stops holding at 700 and the hairline thickens.
  /**
   * HER v4.21 SHAPE — the cascade is out, stems with a head are in.
   *
   * The owner sent her a screenshot of this card on real data where income was about eighteen
   * times the spending, and the cascade fell over: every rung became a hairline. That is not a
   * build fault, it is the form failing. A cascade encodes a post as the DISTANCE BETWEEN TWO
   * RUNGS, so when the sum is forty times the largest post every distance is a hairline — and the
   * 4px floor that used to stand here saved a rung's VISIBILITY, never its POSITION, which in a
   * cascade is half the figure. A stem measures from a shared baseline and is immune to it.
   *
   * `Balance - geldstroom trap.dc.html` claims the opposite — "the scale is always the total,
   * never the largest post" — and she has withdrawn that claim as too strong.
   *
   * WHAT SURVIVES UNCHANGED is the income allocation below. It is the only arithmetic in this
   * hook, it feeds both the strip and every drawer row, and it is carried across verbatim.
   */
  const ladder = useMemo(() => {
    const largest = bars.reduce(
      (m, b) => (!b.isReserve && b.value < 0 ? Math.max(m, Math.abs(b.value)) : m),
      0,
    );
    let leftOfIncome = Math.max(income ?? 0, 0);

    const steps = bars.map((b, i) => {
      const isIncome = i === 0;
      const step = !b.isReserve && b.value < 0;
      // How far the income still reached into this post. Unchanged from the cascade: it is what
      // the strip's mark and each drawer row's dark head are made of.
      let covered = 0;
      if (isIncome) {
        covered = 100;
      } else if (step) {
        const paid = Math.min(leftOfIncome, -b.value);
        leftOfIncome -= paid;
        covered = (paid / -b.value) * 100;
      }
      // A LAYOUT RATIO, never an amount — the same class as the drawer's `share` below. The stem
      // is the post over the largest post, so its LENGTH says how big the post was.
      const pct = step && largest > 0 ? (Math.abs(b.value) / largest) * STEM_MAX : 0;
      return { bar: b, covered, pct };
    });
    return { steps, posts: steps.filter((st) => !st.bar.isReserve && st.bar.value < 0) };
  }, [bars, income]);

  /* THE STRIP'S SPLIT, clamped for drawing only. `coveredPct` is income over spending and runs
     PAST 100 in a month that ended in the black — a true statement about the month and an
     impossible width for an 8px bar. Clamping here rather than in the model keeps the figure the
     model reports untouched. */
  const paidPct = Math.min(100, Math.max(0, barFilledPct));
  // Seven POSTS, not eight bars. Income and "from savings" moved into the 8px strip, where they
  // are one line instead of two columns competing with the posts they paid for.
  const columns = `repeat(${Math.max(ladder.posts.length, 1)}, 1fr)`;
  // The drawer's rows, and the largest of them. Her row bars are the post over the LARGEST post,
  // so the LENGTH of a bar says how big the post was and the dark head inside it says how much of
  // it income paid. The `|| 1` only guards the division when there is no post at all; this is a
  // layout ratio, never an amount.
  const drawerRows = ladder.steps.filter((st) => !st.bar.isReserve && st.bar.value < 0);
  const drawerMax = drawerRows.reduce((m, st) => Math.max(m, Math.abs(st.bar.value)), 0) || 1;
  // The posts income did not reach at all — the trigger's own sentence.
  const fromSavingsOnly = drawerRows.filter((st) => st.covered <= 0.01);

  // The answer, and the sentence that says what it means. A month whose income covered
  // everything never crosses the line, so it has no "this is where it ran out" — there the
  // answer falls back to the largest post, which is the same question ("where did it go")
  // answered without the shortfall half.
  const answer = crossing ?? bars.find((b) => !b.isReserve && b.value < 0) ?? null;
  /**
   * A6 — three reading lines, never more, and the middle one REPLACES the first rather than
   * joining it. Her threshold is one post at 50% or more of the period's spending: at half
   * "dominates" is not arguable and the sentence stays rare. At 40% you would see it in ordinary
   * months and it would lose its weight.
   */
  const DOMINANT_SHARE = 0.5;
  const dominant =
    totalExpense !== null && totalExpense > 0
      ? bars.find(
          (b) => !b.isReserve && b.value < 0 && Math.abs(b.value) >= totalExpense * DOMINANT_SHARE,
        )
      : undefined;
  const reading =
    net != null && net >= 0
      ? t("moneyFlow.readingCovered", { amount: formatEur(net, "row") })
      : dominant
        ? t("moneyFlow.readingDominant", {
            // The post is money OUT, so it keeps its sign: `formatEur` on the raw value writes
            // the minus itself, and stripping it here would make the loudest figure on the card
            // the only unsigned one.
            amount: formatEur(dominant.value, "row"),
            pct: coveredPct,
          })
        : t("moneyFlow.readingCrossed");

  return (
    <section
      id="cashflow"
      /* Her SECOND card measure (G4) — one class, four overrides gone. */
      className={cn("card card-wide flex flex-col gap-[14px]", drawerOpenCardClass(drawerOpen))}
    >
      {/* R17: the whole head STAYS, and it is the only card where that needs saying. Its subtitle
        is not a qualifier but the period the cascade covers — R18's anchor, the first thing you
        would say out loud. Its right-hand slot stays EMPTY: the answer moved down under the head
        where every other card carries it, because a name set in 30px is the answer and a figure
        tucked into the head at 12px was the same card apologising for it. Nothing here is
        detail, so nothing here collapses. */}
      <CardHeader
        iconSize={14}
        /* No margin. This is a flex item in a card that already declares its own gap, so a
          margin ADDS to it — the space under the head measured 28 and 26 against her 16
          and 14, and the answer sat ten pixels low on both wide cards. These were the only
          two CardHeader className overrides on the board. */
        icon={ArrowLeftRight}
        title={t("moneyFlow.title")}
        subtitle={t("moneyFlow.subtitle")}
      />

      {/* THE ANSWER, and on this card it is a NAME. The cascade figure is already standing in
        the KPI band one row up, so an amount here would be the same number twice in one screen;
        what this card knows that the band does not is WHERE the income ran out. Above the shape,
        because the shape is the working — you read the name, and the cascade shows you why. */}
      <div className="flex flex-1 flex-col">
        {/* Figures a failed refresh kept, and when they were last true (#2087). */}
        {showStale && (
          <CardStale
            lastSuccessAt={lastSuccessAt}
            onRetry={() => {
              refetchSummary();
              refetchCats();
            }}
          />
        )}
        {errored ? (
          <ErrorState
            lastSuccessAt={lastSuccessAt}
            onRetry={() => {
              refetchSummary();
              refetchCats();
            }}
          />
        ) : skeleton ? (
          <CardSkeleton />
        ) : hasFigures ? (
          <div
            /* 13, her ijkpunt's measure between a card's blocks — this stood at 15 and the two
              extra pixels are two of the nineteen this card carried over hers in Zen. Measured on
              her v4.32 reference at the same card width, block by block. */
            className={cn("flex flex-col gap-[13px]", dimmed && "opacity-60 transition-opacity")}
          >
            <div className="flex flex-col gap-[5px]">
              {/* A5, her addition: in a period income COVERED, the same 30px slot holds a
                different kind of fact — the largest post rather than the post you ran out on.
                Without a label saying so, good news and bad news look identical in the one
                position the eye goes to first. */}
              {/* THE LABEL IS DETAIL, and that is what puts this card on her Zen measure.
                Measured against her v4.32 ijkpunt at the same width: with the label the pair sits
                at 237.2px, with her gaps at 232.2, and with the label out at 218.7 — her own
                number. Her fixture is a deficit month, so it never draws this label and her
                figure could only ever have been the version without it.

                It is also what her §6 asks for, one class up: the subtitle disappears in Zen
                because secondary text goes, and a micro-label over the answer is secondary text.
                Nothing is lost — the reading line below the name stays, and it already says which
                kind of month this is ("je inkomen dekte de hele periode"). The label only marks
                that distinction faster; the sentence carries it. */}
              {net >= 0 && (
                <CardDetail>
                  <span className="label-group">{t("moneyFlow.answerLabelLargest")}</span>
                </CardDetail>
              )}
              <span className="num text-[30px] leading-none text-text-primary">
                {answer?.label ?? t("moneyFlow.title")}
              </span>
              {/* THE READING LINE IS DETAIL NOW — the owner's ruling of 10 September 2026, which reverses R18 for this
                line: a resting board holds the answer and nothing that explains it. The four
                cards that still spoke in Zen were exactly the four with a reading line.
                The comment above still argues for keeping it and stays: it was right under R18,
                and it is the rule that changed rather than the reasoning. The name above this
                sentence is the answer, and it does not move. */}
              <CardDetail className="text-pretty text-[11.5px] leading-[1.45] text-text-muted">
                {reading}
              </CardDetail>
            </div>

            {/* 5, hers — the shape and the row of names under it are one object, and 8 set
              them apart as two. Three of the nineteen pixels. */}
            <div className="flex flex-col gap-[5px]">
              <div
                /* `flex-col` with the strip as a `flex-none` child and the stems taking the rest:
                  8 + 7 + 77 = her 92. A CSS VARIABLE, not a height — R17 clamps this band to 60px
                  in the resting state, and an inline `height` beats any stylesheet rule without
                  !important. Handing the value to CSS lets the rest-mode rule win the way it was
                  written to, and this shape is the first one that CAN be clamped: the cascade was
                  sized in pixels, so the 60px rule parsed cleanly and only made it spill. */
                className="relative flex flex-col gap-[7px]"
                style={{ "--band": `${BAND}px`, height: undefined } as React.CSSProperties}
                role="img"
                aria-label={t("moneyFlow.ariaFlow", { period: periodLabel })}
              >
                {/* THE BAR IS DETAIL IN ZEN, and the stems are what stays — her v4.32 §6.
                  Zen showed Geldstroom a bare line where Uitgavenpatroon shows its day strip, so
                  the two wide cards in one row said different KINDS of thing at rest. The rule she
                  gives is that they show the same kinds in the same order: the bar and the two
                  figures under it are the counterpart of the weekday block Uitgavenpatroon also
                  hides, and the stems are the counterpart of its day strip.

                  `axis` stays the default column: this block collapses inside a flex COLUMN, so a
                  row collapse would free nothing. The band's own 60px clamp
                  (`[data-rest="on"] #cashflow [role="img"]` in globals.css) then belongs to the
                  stems alone, which is what makes them read as the shape rather than as a
                  leftover. */}
                <CardDetail className="flex flex-col gap-[7px]">
                  {/* THE INCOME LINE — 8px, and it replaces the dashed waterline the cascade had.
                    Dark is what income paid for, hatched is what came out of savings, and the 1.5px
                    mark in the card's own colour is where the income ran out. It carries NO amount:
                    the cashflow figure stands in the KPI band two rows up and again in the drawer's
                    foot, and her own study is called "showing the shortfall without repeating the
                    cashflow figure". */}
                  <div className="relative flex h-[8px] flex-none overflow-hidden rounded-full">
                    <i aria-hidden style={{ width: `${paidPct}%`, background: FILL_PAID }} />
                    {/* THE REST OF THE TRACK. Hatched on a deficit — that part was paid out of
                      savings — and EMPTY on a surplus, where it is income that simply went unspent.
                      Hatching it there would claim savings paid for something nobody bought. */}
                    <i
                      aria-hidden
                      style={{
                        width: `${100 - paidPct}%`,
                        backgroundColor: FILL_STEP,
                        backgroundImage: isSurplus ? undefined : HATCH,
                      }}
                    />
                    {paidPct > 0 && paidPct < 100 && (
                      <i
                        aria-hidden
                        className="absolute -bottom-[2px] -top-[2px] w-[1.5px]"
                        style={{ left: `${paidPct}%`, background: "rgb(var(--c-bg-surface))" }}
                      />
                    )}
                  </div>

                  {/* THE TWO FIGURES THE BAR IS MADE OF, and nothing more — her v4.29. Fixed text,
                    9px, `--c-text-subtle` (her `--ink3`), no colour: this is not a third answer, it
                    is the scale the bar above is drawn on. Our own words for the two: the card says
                    "Uitgaven" everywhere else and a second term for one figure would be a second
                    vocabulary. */}
                  <div className="flex flex-none items-baseline justify-between text-[9px] leading-none text-text-subtle">
                    <span className="tabular">
                      {t("moneyFlow.income")} {formatEur(income, "row")}
                    </span>
                    <span className="tabular">
                      {t("moneyFlow.expenses")} {formatEur(totalExpense, "row")}
                    </span>
                  </div>
                </CardDetail>

                {/* THE STEMS — 3px wide on a shared baseline, each with an 8px head. The head is
                  what makes a 3px line readable at a glance: it gives the eye a target to compare
                  where a bare hairline gives it none. */}
                {/* TWO LAYERS OF ONE GRID, her instruction and her reason: on a single layer
                  the amount and its stem drift apart at the next change. Both read the same
                  `st.pct`, so they cannot.

                  `mt-[18px]` is the headroom her order asks for (14–20px): the amounts sit 12px
                  above their own stem, and the tallest stem is 100% of this box — without the
                  margin its figure would be drawn over whatever stands above the band. Taking it
                  from the box rather than adding it around keeps the stems' arithmetic untouched. */}
                <div
                  className="relative mt-[18px] grid min-h-0 flex-1 items-end gap-[2px]"
                  style={{ gridTemplateColumns: columns }}
                  /* R17's shape token, her v4.32 §6 — `staven` is the shape, `onder` is where it
                    sits. MEASURED INERT: adding it moves no pixel here, because the rule it keys
                    (`[data-rest="on"] .card:has([data-vorm~="onder"])`, space-between) has nothing
                    to distribute once the card's content fills it. It is in because it is what
                    makes the card DECLARE its shape the way the other ten do, which is the thing
                    `check-vorm.mjs` exists to keep honest — not because it changes the drawing. */
                  data-vorm="staven onder"
                >
                  <div
                    aria-hidden
                    className="pointer-events-none absolute inset-0 grid gap-[2px]"
                    style={{ gridTemplateColumns: columns }}
                  >
                    {ladder.posts.map((st) => (
                      <span key={"amt-" + st.bar.key} className="relative">
                        <span
                          className="tabular absolute left-1/2 -translate-x-1/2 whitespace-nowrap text-[9px] leading-none text-text-subtle"
                          style={{ bottom: `calc(${st.pct.toFixed(1)}% + 12px)` }}
                        >
                          {/* MAGNITUDE, NO SIGN. R28: "the rule governs amounts that can go
                            both ways — a one-directional amount takes no sign at all", her ruling
                            of 17 August. This column is eight expense posts: there is no opposite
                            direction, so the minus carries no information and borrows a meaning
                            that is not there — a "− € 1.415" reads as something being wrong where
                            it is simply what the month cost. Her reference draws them unsigned too.
                            The same `Math.abs` the drawer thirty lines below already used: that
                            one was right while this layer was wrong. */}
                          {formatEur(Math.abs(st.bar.value), "row")}
                        </span>
                      </span>
                    ))}
                  </div>
                  {ladder.posts.map((st) => {
                    /* HER ZENDING OF 14 SEPTEMBER 2026: head and stem in the colour of the post's
                       FAMILY — the head the token itself, the stem the token mixed with 35% of the
                       surface, "zodat de kop het punt blijft". The dark tone that used to single
                       out the post the headline names goes with it: one channel carries one
                       meaning, and the sentence above already points at its post by name. A post
                       that is not a category — the roll-up, Uncategorised — draws the neutral. */
                    const mark = st.bar.mark ?? categoryMarkColor(null);
                    return (
                      <span
                        key={st.bar.key}
                        className="relative mx-auto w-[3px] rounded-t-[2px]"
                        style={{
                          height: `${st.pct.toFixed(1)}%`,
                          background: categoryStemColor(mark),
                        }}
                      >
                        <i
                          aria-hidden
                          className="absolute -left-[2.5px] -top-[4px] h-[8px] w-[8px] rounded-full"
                          style={{ background: mark, boxShadow: CATEGORY_MARK_HAIRLINE }}
                        />
                      </span>
                    );
                  })}
                </div>
              </div>

              {/* The axis: ONE line, the names, full and clipped with an ellipsis — her v4.29
                withdrew the abbreviation table she had asked for in v4.28: `Bood.`, `Vaste k.`
                were seven Dutch demo names, not a rule, and with 22 locales and free-text
                category names there is no rule to give.

                THE AMOUNTS ARE BACK ABOVE THE STEMS, which reverses what this comment used to
                say. They were moved into the drawer because on the axis they made the scale two
                rows tall; her v4.29 puts them on their own layer above the stems instead, where
                they cost the axis nothing. The old sentence is gone rather than left standing
                next to the thing that contradicts it. */}
              <div className="grid gap-[2px]" style={{ gridTemplateColumns: columns }}>
                {ladder.posts.map((st) => (
                  <span
                    key={"lbl-" + st.bar.key}
                    /* `leading-[normal]`, or a 9px label inherits 1.5 and stands 13.5px tall where
                      hers paints 9 — three pixels this card cannot spare if it is to measure the
                      same height as Uitgavenpatroon. */
                    className="truncate text-center text-[9px] leading-[normal] text-text-muted"
                    title={`${st.bar.label} · ${formatEur(st.bar.value, "row")}`}
                  >
                    {st.bar.label}
                  </span>
                ))}
              </div>
            </div>
          </div>
        ) : hasAnswer ? (
          /* EMPTY — the mechanism, not the absence, and no € 0,00 standing in for it. The period
             simply has nothing booked in it yet; there is no action that brings the cascade
             forward, so the line stands alone. */
          <CardEmpty>{t("moneyFlow.emptyMechanism")}</CardEmpty>
        ) : null}
      </div>

      {/* THE LOOSE FOOTNOTE IS GONE — her v4.29 §5. Two blocks stood here, a shortfall one
        and a surplus one, each a bullet over its own rule. Both said in a second sentence what
        the reading line above the bar already says, and the card carried three text blocks where
        her drawing has two: the reading line, and the drawer's trigger.
        The i18n keys stay: `moneyFlow.coverageFootnote` and `.insightSurplus` are now unread,
        like `.insightDeficit` already was, and pulling three strings out of 22 locale files is a
        larger change than this order asks for. */}
      {/* HER DRAWER: the amount per post, with each post's own income/savings split. This is
        where the figures that used to sit above the axis names belong — one bar per post, dark
        for what income covered, and the amount at the end. The trigger says what the drawer is
        about before you open it: how many posts came entirely out of savings, and what they
        came to. */}
      {hasFigures && !errored && (
        <CardDetail className="-mt-[4px]">
          {/* `empty` when nothing is behind it: the row keeps its sentence and loses its
            chevron, and stops being a button. Her v4.8 ruling — a drawer that opens onto an
            em-dash promises content and delivers a hole. */}
          <CardDrawerTrigger
            controls={drawerId}
            open={drawerOpen}
            onToggle={toggleDrawer}
            empty={fromSavingsOnly.length === 0}
          >
            {t("moneyFlow.drawerTrigger", {
              count: fromSavingsOnly.length,
              amount: formatEur(
                sumAmounts(
                  fromSavingsOnly.map((b) => Math.abs(b.bar.value)),
                  categories?.base_currency ?? getBaseCurrency(),
                ),
                "row",
              ),
            })}
          </CardDrawerTrigger>
        </CardDetail>
      )}

      <CardDrawer id={drawerId} open={drawerOpen} label={t("moneyFlow.drawerTitle")}>
        <span className="label-group">{t("moneyFlow.drawerTitle")}</span>
        <div className="flex flex-col gap-[7px]">
          {drawerRows.map((st) => {
            // A share of the track, not an amount: the covered split divides this LENGTH, so the
            // dark head still reads as "income paid this much of it" while the bar itself now
            // reads as "this is how big the post was". Ours ran every bar the full width, which
            // made the smallest post and the largest one the same shape.
            const share = Math.abs(st.bar.value) / drawerMax;
            return (
              <div key={"row-" + st.bar.key} className="flex items-center gap-[10px]">
                <span className="w-[104px] flex-none truncate text-[11.5px] text-text-primary">
                  {st.bar.label}
                </span>
                <span
                  className="flex h-[7px] flex-1 overflow-hidden rounded-[3px]"
                  style={{ background: "rgb(var(--c-bg-elevated))" }}
                >
                  <i style={{ width: `${st.covered * share}%`, background: FILL_PAID }} />
                  <i
                    style={{
                      width: `${(100 - st.covered) * share}%`,
                      background: FILL_STEP,
                      boxShadow: FILL_HAIR,
                    }}
                  />
                </span>
                <span className="num tabular w-[52px] flex-none text-right text-[13px] text-text-primary">
                  {formatEur(Math.abs(st.bar.value), "row")}
                </span>
              </div>
            );
          })}
        </div>
        {/* HER CLOSING ROW, and it is the drawer's point rather than its sum. The rows above say
          what each post cost; this says what the month could not pay for itself — the money that
          left the savings account and has to go back. It is LARGER than the trigger's figure on
          purpose, and that is not a disagreement: the trigger counts only the posts income never
          reached at all, while this also carries the savings half of the post income ran out
          inside. It is drawn only when the month actually crossed the line; in a covered month
          nothing was topped up and a row reading € 0 would be the drawer inventing a worry. */}
        {net != null && net < 0 && (
          <div className="flex items-baseline justify-between gap-[10px] border-t border-border-soft pt-[9px] text-[11.5px] text-text-muted">
            <span>{t("moneyFlow.drawerToppedUp")}</span>
            <span className="num tabular flex-none text-[13px] text-text-primary">
              {formatEur(-net, "row")}
            </span>
          </div>
        )}
      </CardDrawer>
    </section>
  );
});
