"use client";

import { useState, useMemo, useEffect } from "react";
import { TrendingUp, ChevronLeft, ChevronRight, ChevronDown } from "lucide-react";
import { useCategoryName, useFirstWholeMonth, useMultiCategoryTrend } from "@/hooks/use-api";
import { useRestMode } from "@/hooks/use-rest-mode";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { cn, formatEur, formatPercent } from "@/lib/utils";
import { installationToday } from "@/lib/dates";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";
import { useT } from "@/lib/i18n/context";
import { displayCategoryName } from "@/lib/category-name";
import { CardAnswer, CardTile } from "@/components/ui/card-header";
import { CardDetail } from "@/components/ui/card-detail";
import { topShareClaim } from "@/components/dashboard/category-trend-share";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { heatFor } from "@/lib/colors";
import { useChartColors } from "@/hooks/use-chart-colors";
import { CardDashLegend, CardEmpty, CardSkeleton, CardStale } from "./card-states";
import { ErrorState } from "./error-state";
import type { CategoryTrendMultiItem } from "@/lib/types";
import { stroke16 } from "@/lib/icon-stroke";
import { BoardCardMenu } from "@/components/ui/card-menu";
import { deel } from "@/lib/vorm";
import { useCardRest } from "@/hooks/use-rest-mode";

const NAME_W = 130; // category-name column (px)
const TOTAL_W = 54; // year-total column (px)
// Per-row intensity gamma (<1): lifts the smaller months so a category with one dominant
// month (e.g. annual insurance) doesn't wash the other 11 cells to near-blank.

const GUIDE = "rgb(var(--c-text-muted))";

function shortMonth(idx: number, locale: string) {
  return new Intl.DateTimeFormat(locale, { month: "short" }).format(new Date(2024, idx, 1));
}

interface Row {
  id: string;
  name: string;
  months: (number | null)[];
  /** Null when a month was not measured (#1349); `rank` is what the known months add up to. */
  total: number | null;
  rank: number;
  rowMax: number;
  color: string;
}

export function CategoryTrendCard({
  period,
}: {
  /**
   * READ FOR ONE THING ONLY: which month the axis should name.
   *
   * This card does not follow the period and should not — it is a calendar year of twelve
   * columns, and asked to show one month it becomes one column. What was missing is smaller:
   * with the header on March, nothing here said which column March was. The month strip is
   * already an axis (R23), so the axis says it.
   */
  period?: { from_date?: string; to_date?: string };
} = {}) {
  const t = useT();
  /* THE NAME IS LOOKED UP BY ID, not taken from the server's field. `category_name` is the
     DATABASE name — English on every install, because that is what the seeded categories
     are called — so a Dutch reader met "Groceries" under a card titled "Trends per
     categorie". `categoryNames.<id>` holds the translation in all 22 locale files and this
     card was the one surface not asking for it. */
  const catName = useCategoryName();
  const { CHART_PALETTE: FALLBACK_COLORS, getCategoryColor, HEAT } = useChartColors();
  const locale = getActiveBcp47();
  const currentYear = installationToday().getFullYear();
  const [year, setYear] = useState(currentYear);
  const { data, isFetching, isError, refetch, dataUpdatedAt } = useMultiCategoryTrend(year);
  // The year before, for the one thing this card is actually about: who grew hardest. Same
  // endpoint, one year back — TanStack caches it, and stepping the year re-uses what is there.
  const { data: prevData } = useMultiCategoryTrend(year - 1);

  const items = useMemo(() => data ?? [], [data]);

  /* HOW MANY MONTHS THIS INSTALL HAS: those with spending in the two years the card already
    fetches, and for the empty branch (`monthsSoFar`) the months the whole ledger spans from its
    first booking day when that is more (`ledgerMonths`, read off the string: `new Date` is UTC).
    Her waiting cards count DOWN instead of naming a condition — "Trends hebben drie maanden
    nodig om iets te betekenen. Je hebt één maand — nog twee te gaan" — and a count is the one
    thing the empty branch below never had: it fires on `rows.length === 0`, which says this
    YEAR is empty and nothing about how far along the reader is.

    The threshold in the sentence is OUR two, not her three. The ribbon needs a second column
    before it can show a direction at all; a third is where she says a trend starts to MEAN
    something, and promising that would make the card wait for something it does not wait for.
    Same reasoning as `netWorthTrend`, and the same shape. */
  const monthsWithData = useMemo(() => {
    const seen = new Set<string>();
    for (const [yr, list] of [
      [year, items],
      [year - 1, prevData ?? []],
    ] as const) {
      for (const it of list) {
        (it.months ?? []).forEach((value, index) => {
          if ((value ?? 0) > 0) seen.add(`${yr}-${index}`);
        });
      }
    }
    return seen.size;
  }, [items, prevData, year]);
  const ledger = useFirstWholeMonth().data;
  const ledgerStart = ledger?.cashflow_first_day;
  /* The span counts for a year before the ledger began, or once the ledger holds spending in any
    year, the two shown or not (#2150): from its first year on, a year of income alone has no month
    for these trends yet (her B16 of 5 October 2026), so it reads "none yet". */
  const ledgerMonths =
    ledgerStart &&
    (year < Number(ledgerStart.slice(0, 4)) ||
      monthsWithData > 0 ||
      ledger?.cashflow_first_spend_day != null)
      ? currentYear * 12 +
        installationToday().getMonth() -
        (Number(ledgerStart.slice(0, 4)) * 12 + Number(ledgerStart.slice(5, 7)) - 1) +
        1
      : 0;
  const monthsSoFar = Math.max(monthsWithData, ledgerMonths);
  const [hoverMonth, setHoverMonth] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);
  const { rest } = useRestMode();
  /* PER CARD for the shape, board-wide for the year reset above — and they are genuinely
     different questions. `useRestMode().rest` is "is the board resting", which is what should
     reset the stepper; `useCardRest()` is "is THIS card resting", which is what decides whether
     its shape thins, because a reader can keep one card full. Named `cardRest` so the two are
     never mistaken for each other in this file. */
  const cardRest = useCardRest();

  // Both pieces of state below outlive the things that set them, so rest RESETS them instead of
  // hiding them. The stepper owns the year the ANSWER names ("2024 · 9 categories · …"): hidden
  // while set to 2024, the card would keep answering for a year the reader can no longer see or
  // step back from. And a hover that was live when the ribbon left never gets its mouse-leave,
  // which would freeze the head on a month name and a month total.
  useEffect(() => {
    if (!rest) return;
    setYear(currentYear);
    setHoverMonth(null);
  }, [rest, currentYear]);

  const monthInitials = useMemo(
    () => Array.from({ length: 12 }, (_, i) => shortMonth(i, locale).charAt(0).toUpperCase()),
    [locale],
  );
  const monthNames = useMemo(
    () => Array.from({ length: 12 }, (_, i) => shortMonth(i, locale)),
    [locale],
  );

  // One row per category, intensity self-scaled to its own peak, sorted by year total.
  const rows = useMemo<Row[]>(() => {
    return items
      .map((it: CategoryTrendMultiItem, idx) => {
        const months = (it.months ?? []).slice(0, 12);
        while (months.length < 12) months.push(0);
        /* A MONTH NOT MEASURED IS NOT € 0 (#1349). A month in a currency with no rate arrives as
           null; its cell draws the empty track the unobserved months use, and the row's total is
           unknown with it. The known months still rank the row and scale its cells. */
        const known = months.filter((m): m is number => m != null);
        const rank = sumAmounts(known, getBaseCurrency()) ?? 0;
        return {
          id: it.category_id,
          /* AND NEVER AN IDENTIFIER. A transaction whose category row is gone reaches the
             endpoint's `cat_meta.get(cid, (cid, None))`, which hands over the ID AS THE
             NAME — `cat_shopping` was printed to a reader as though it were a category.
             Looking the id up rescues every curated one; the guard below catches the rest,
             because a reader may meet a category with no name but never a database key. */
          name: displayCategoryName(catName(it.category_id, it.category_name), t),
          months,
          total: known.length === months.length ? rank : null,
          rank,
          rowMax: Math.max(1, ...known),
          color: getCategoryColor(
            it.category_id,
            it.color ?? FALLBACK_COLORS[idx % FALLBACK_COLORS.length]!,
          ),
        };
      })
      .filter((r) => r.rank > 0)
      .sort((a, b) => b.rank - a.rank);
    /* `catName` AND `t` BELONG HERE, and not only because eslint says so. `catName` closes over the
     active locale: left out, this memo keeps the names it built on first render, and switching
     language in the header would redraw the card in the old one until something else happened to
     invalidate it — the same defect this change exists to fix, arriving through the back door. */
  }, [items, getCategoryColor, FALLBACK_COLORS, catName, t]);

  // Gated on ROWS, not on the raw response: a year whose categories all sum to zero is filtered
  // out below, so counting the response would call the card "filled" while it has nothing to draw.
  /* `isFetching`, NOT `isLoading`. TanStack holds `isLoading` true only while there is nothing
     yet, so `dimmed` — which is `loading AND has figures` — was a term that could never be true
     on this card: the refresh state her table describes ("bij een VERVERS blijven de oude
     cijfers op 60% opacity") was written here, wired here, and unreachable here. A refresh
     redrew the card at full strength with no sign that anything was happening. */
  const { skeleton, dimmed } = useSkeletonGate(isFetching, rows.length > 0);
  const { errored, showStale } = useStaleFallback(isError, rows.length > 0);

  // A column with one month not measured has no total (#1349): the dash, not a smaller sum.
  const hoverValues = hoverMonth != null ? rows.map((r) => r.months[hoverMonth] ?? null) : [];
  const hoverTotal = sumAmounts(hoverValues, getBaseCurrency());

  // Five rows, then a button. No card on this board scrolls — a work surface paginates and a
  // summary card shows a handful and offers the rest.
  const VISIBLE_ROWS = 5;
  const visibleRows = showAll ? rows : rows.slice(0, VISIBLE_ROWS);
  const rowTotals = rows.map((r) => r.total);
  const yearTotal = sumAmounts(rowTotals, getBaseCurrency());

  /**
   * WHO GREW HARDEST — the card's answer, and not the year's total.
   *
   * "Trends shows who grew hardest, not the total" is her line, and the ribbon agrees with it:
   * a grid of intensities says nothing about size, so a sum on top of it answers a question the
   * shape underneath never asked. Compared as MONTHLY AVERAGES rather than totals, because a
   * year in progress has fewer months in it than the one before and the raw sums would show
   * every category shrinking.
   */
  /**
   * THE RISER IS COMPARED OVER THE WINDOW THIS CARD ANSWERS: a year against a year.
   *
   * It used to divide each side by "months with data" and call the result a MONTHLY figure. On a
   * category paid in bursts that divisor is 1, so the year's whole total was printed as a month:
   * "Verbouwing groeide van EUR 17.419 naar EUR 29.474 per maand" — a plausible number inside a
   * correct sentence, and untrue. Same class as reading a year-over-year rise off a field that
   * compares three payments with three payments: nothing about it looks wrong.
   *
   * Two totals, one label, and the percentage rides on the same two numbers — so the sentence and
   * the figure beside it cannot disagree about which rise is the biggest.
   */
  const firstFutureMonth = year === currentYear ? installationToday().getMonth() : 12;
  /* THE OTHER UNOBSERVED END OF THE YEAR. `firstFutureMonth` marks the months that have not
     happened yet; this marks the ones that had not happened when the ledger began. Both are cells
     the card has nothing to say about, and the comment on the cell below already gives the reason
     they may not look like a zero.

     Read off the ANSWER and not off a row: it is a property of the ledger, so every row carries
     the same value, and a per-row reading would let two categories disagree about when the
     history started. `- 1` because the server counts months from 1 and the ribbon from 0. */
  const firstObservedMonth = Math.max(0, (items[0]?.observed_from_month ?? 1) - 1);
  const riser = useMemo(() => {
    /* THE SAME MONTHS ON BOTH SIDES. The server clamps the CURRENT year to the months that have
       happened (#904) and returns a FINISHED year whole, so a raw total against a raw total
       compares nine months with twelve and prints the shortfall as shrinkage: a category spending
       a steady EUR 100 a month reads minus 25% in September and is dropped by `pct <= 0`.

       Only COMPLETE months count, on both sides. `firstFutureMonth` is the index this card
       already hatches from, so it is the number of months that have finished — using the running
       month instead would compare a partial September against a whole one, the same asymmetry a
       size smaller. BOTH sides take this window — trimming only the prior one would ship eight
       months against nine, the same fault a size smaller again. What is not touched is `r.total`,
       the year total and every ribbon cell: those are the figures a reader reads off the row, and
       they are right. A past year keeps all twelve against all twelve. In January there is no
       complete month, no comparison to make, and the card falls back to its year sentence. */
    const monthsCompared = firstFutureMonth;
    const prev = new Map<string, number>();
    for (const it of prevData ?? []) {
      const ms = (it.months ?? []).slice(0, monthsCompared);
      // A month not measured on either side leaves the category out: a rise against a gap is a
      // guess (#1349).
      if (!ms.every((b): b is number => b != null)) continue;
      prev.set(it.category_id, sumAmounts(ms, getBaseCurrency()) ?? 0);
    }
    let best: { name: string; pct: number; from: number; to: number } | null = null;
    for (const r of rows) {
      const before = prev.get(r.id);
      if (!before || before <= 0) continue;
      /* `r.total` IS THE WHOLE ELAPSED YEAR, partial running month included, and trimming only
         the prior side would ship eight months against nine — the same fault, smaller. Both
         sides take `monthsCompared`. `r.total` itself is left alone: it is the row total the
         ribbon prints, and it is right. */
      const nowMonths = r.months.slice(0, monthsCompared);
      if (!nowMonths.every((b): b is number => b != null)) continue;
      const now = sumAmounts(nowMonths, getBaseCurrency()) ?? 0;
      const pct = ((now - before) / before) * 100;
      if (pct <= 0) continue;
      if (!best || pct > best.pct) best = { name: r.name, pct, from: before, to: now };
    }
    return best;
  }, [rows, prevData, firstFutureMonth]);
  const topRow = rows[0] ?? null;
  /* THE SHARE WAITS FOR A SECOND MONTH (#762). It read `topRow.total / yearTotal` with no floor, so
     on a three-day ledger one grocery receipt became "Boodschappen alleen is 40%" standing beside
     the word for the year. `topShareClaim` carries the floor and the measurement behind it. */
  const topShare = topShareClaim(topRow?.total, yearTotal ?? Number.NaN, monthsWithData);
  /* HER F13 LINE (her answer B3 of 24 September 2026), read off the values that print the dash:
     the year's total in the answer stays at rest, a row's total is detail. Only the rows on screen
     count — an unmeasured month draws a track and no glyph, and a folded row prints nothing. */
  const answerDash = !riser && yearTotal == null;
  const detailDash = visibleRows.some((r) => r.total == null);

  /**
   * THE CELLS CARRY THE HEAT RAMP, not the category's own colour.
   *
   * Her line is one sentence and it decides the whole ribbon: "the CELLS use the heatmap series:
   * that is intensity, not identity". Tinting each row in its category's hue made the ramp mean
   * two things at once — how much, and which category — so a dark cell in one row and a dark
   * cell in the next were not comparable, which is the only thing a ribbon is for. The name
   * beside the row already carries the identity.
   *
   * Same `heatFor` the phone card uses, deliberately: two bucketings of one ramp are two answers
   * to the same question.
   */
  const cellFill = (v: number, rowMax: number) =>
    v <= 0 ? "transparent" : heatFor(v, rowMax, HEAT);
  // A month that has not happened yet is not an empty month. Hers greys them in --line-soft so
  // the row reads as "so far this year" rather than "nothing spent in December".
  // The index of the month we are IN — partial — with everything after it not yet happened.
  /* The chosen column, or -1. Null when the header is not on a single month (a quarter, a year,
     a range) — an axis cannot point at four columns at once, and marking the first of them
     would be a quiet lie. And only when the year the reader is stepping through is the year the
     header holds: the same month number in another year is a different month. */
  const chosenMonth = (() => {
    const from = period?.from_date;
    const to = period?.to_date;
    if (!from || !to || from.slice(0, 7) !== to.slice(0, 7)) return -1;
    if (Number(from.slice(0, 4)) !== year) return -1;
    return Number(from.slice(5, 7)) - 1;
  })();
  /** Her top-up texture, reused: this cell is real but not finished. */
  const PARTIAL_HATCH =
    "repeating-linear-gradient(-45deg, rgb(var(--h4) / 0.5) 0 1px, transparent 1px 4px)";

  const Axis = (
    <div className="flex items-center gap-[10px]">
      <span className="flex-shrink-0" style={{ width: NAME_W }} />
      <div className="flex-1 grid grid-cols-12 gap-[2px]">
        {monthInitials.map((m, i) => (
          <span
            key={i}
            /* THE MONTH STRIP IS AN AXIS, and her round-7 ruling sizes and inks it as one:
              9px on the desktop (10.5 on the phone, R23) in `--ink3` — which is our
              `--c-text-muted`, measured off her tokens. It sat at 10.5px in `--c-text-subtle`,
              one rung too large and one step too light: R3 reserves subtle for what can be
              LEFT OUT without losing information, and a ribbon whose columns are unlabelled
              says which category is warm but not when. */
            className="text-[9px] leading-none text-center tabular-nums"
            style={{
              /* Three states on one ruler, and they never collide because the strongest wins:
                the column being POINTED AT, the column the HEADER asks about, and the rest. The
                chosen one takes the primary ink rather than the axis grey, which is the same
                move the other trend card's axis makes for the same reason. */
              color: chosenMonth === i && hoverMonth == null ? "rgb(var(--c-text-primary))" : GUIDE,
              fontWeight: hoverMonth === i || (chosenMonth === i && hoverMonth == null) ? 600 : 400,
              opacity: i > firstFutureMonth || i < firstObservedMonth ? 0.4 : 1,
            }}
          >
            {m}
          </span>
        ))}
      </div>
      <span className="flex-shrink-0" style={{ width: TOTAL_W }} />
    </div>
  );

  return (
    <div className="card flex flex-col gap-[15px]">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-[11px] min-w-0">
          {/* The shared tile, which is also the grip. This head is hand-rolled because the
            hover reading rewrites the title, and drawing its own 27px span cost the card its
            drag handle: it could not be moved at all. */}
          <CardTile icon={TrendingUp} />
          <div className="min-w-0">
            <p className="font-serif text-[17px] leading-[1.2] text-text-primary truncate [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]">
              {hoverMonth != null ? (
                <>
                  {monthNames[hoverMonth]}{" "}
                  {/* ON THE TITLE'S OWN LINE, and that is the whole of this change. The reading
                    used to arrive as a SECOND line under the title, which grew the head from 27px
                    to 36 and the card from 365 to 375 — measured — so pointing at the ribbon
                    pushed every card below it down by ten pixels, and running along the months
                    made the column bounce. An 11.5px inline inside a 17px line box at leading 1.2
                    computes 13.8 against 20.4, so it cannot lengthen the line. */}
                  <span className="text-[11.5px] font-semibold tabular-nums text-text-muted">
                    {formatEur(hoverTotal, "row")}
                  </span>
                </>
              ) : (
                t("categoryTrend.title")
              )}
            </p>
            {/* THE SUBTITLE IS GONE with R18 v4.1, and her reasoning is that it never earned its
              line: "per maand, 2026" repeated the year the reading line now carries and the "per
              maand" that already ends it, and being a subtitle it left in rest — which is why
              R18 chose the reading line in the first place. What survives is the hover reading,
              which is not a subtitle but the month you are pointing at, and it now sits on the
              title's own line so the head cannot change height. It is still detail: it exists
              only while the ribbon is pointed at, and the ribbon is inside CardDetail, so the
              rest state never has it. */}
          </div>
        </div>
        {/* Year picker */}
        {/* Her year stepper: ONE pill on the control ground at radius 999, the year at 12px in
          the secondary ink, and 8px chevrons at stroke 1.8. Ours was a 8px-radius box holding
          two 24px buttons around a 12.5px medium year — a segmented control where the design
          has a label you can step. */}
        {/* R17: DETAIL — a stepper is a way INTO another year, and rest is the year you are in.
          The pill's own classes move onto the marker, so the head stays a two-item row and the
          title group keeps its place when the pill goes. */}
        <CardDetail className="flex flex-shrink-0 items-center gap-[9px] rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[8px] py-[4px] text-[11.5px] leading-[16px] text-text-secondary">
          <button
            onClick={() => setYear((y) => y - 1)}
            className="flex items-center text-text-muted transition-colors hover:text-text-primary"
            aria-label={t("reports.prevYear")}
          >
            <ChevronLeft size={8} strokeWidth={stroke16(1.8)} />
          </button>
          <span className="tabular-nums select-none">{year}</span>
          <button
            onClick={() => setYear((y) => y + 1)}
            disabled={year >= currentYear}
            className="flex items-center text-text-muted transition-colors hover:text-text-primary disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed"
            aria-label={t("reports.nextYear")}
          >
            <ChevronRight size={8} strokeWidth={stroke16(1.8)} />
          </button>
        </CardDetail>
        {/* `[own control] [menu]`, gap 4, menu outermost — her ruling of 16 August. The slot
          is always reserved so revealing the mark on hover moves nothing. */}
        <div className="h-[24px] w-[24px] flex-none">
          <BoardCardMenu />
        </div>
      </div>

      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {errored ? (
        // The head above renders in every state, so the card holds its place while a retry is in
        // flight — only the answer and the ribbon are replaced. Warn, not danger: a year that
        // could not be fetched is a request that failed, not a figure that is wrong.
        <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
      ) : skeleton ? (
        // R17: DETAIL — the skeleton is the ribbon arriving, so it leaves with it; a resting card
        // must not fill with placeholders for rows it is not going to show. Two row bars and not
        // the seven this card ends up with: seven promise a fill the data may not make.
        <CardDetail>
          <CardSkeleton />
        </CardDetail>
      ) : rows.length === 0 ? (
        // STAYS. With no rows there is no answer either — the CardAnswer below only renders when
        // there are — so this line IS how things stand for this card, and rest that left a title
        // over an empty box would be hiding the answer, not the detail. No action beside it: the
        // head's own year stepper is already the one thing that reaches a year that has figures.
        <CardEmpty>
          {monthsSoFar === 0
            ? t("categoryTrend.emptyMechanism")
            : monthsSoFar === 1
              ? t("categoryTrend.emptyLine")
              : /* Two months or more exist, so the reader is not waiting — they stepped the year
                  stepper onto a year that has nothing. A countdown there would be counting down
                  something that already happened, and that is what the sentence did: it promised
                  rows "once this year has a month behind it" to a reader who has years of them.
                  It also took a `{year}` the string had no place for, so the one fact that makes
                  the line actionable — WHICH year is empty — was passed in and dropped. */
                t("categoryTrend.emptyYear", { year })}
        </CardEmpty>
      ) : (
        // A refresh keeps the figures the reader is in the middle of using, at 60%, rather than
        // pulling them for a skeleton. The 17px gap moves onto this wrapper so the answer and the
        // ribbon keep the spacing they had as siblings of the head.
        <div className={cn("flex flex-col gap-[17px]", dimmed && "opacity-60 transition-opacity")}>
          {/* The card's answer: what the year came to, read as how many categories carried it and
            how much the biggest one is on its own. The ribbon shows the SHAPE well and says
            nothing about the size, so the card had no figure at all. */}
          <CardAnswer
            /* THROUGH THE FORMATTER. Hand-built, this rounded to whole units at every size — so a
              category up 3.4% read "+3%" on a card whose own rule keeps a decimal below ten — and
              it spelled its own plus, which is the rule `formatPercent` carries. */
            value={riser ? formatPercent(riser.pct, true) : formatEur(yearTotal, "sum")}
            // Anchor: the card's own year stepper — /dashboard/multi-category-trend takes a YEAR
            // and sums Jan-Dec of it, so this card never follows the header's period. Said first,
            // as the answer to "which period am I reading", not as a footnote.
            /* R18 v4.1: THE PERIOD RIDES ALONG, it does not go in front. Her rule and her
               words — "Shoppen groeide in 2026 hardst" — where ours put "kalenderjaar 2026 ·"
               as a clause of its own, which made the period a fourth part of a sentence that
               already had three and turned wrapping into arithmetic rather than bad luck. The
               year now hangs on the verb, which was already doing the time-work. Where there is
               no riser and therefore no verb, it falls back to her front form: one word. */
            note={[
              /* THE CLAUSE WITH THE FIGURE GOES FIRST, because clauses are shed from the BACK and
                the first is never dropped. This card was the one place on the board where that
                went wrong: it read "Verbouwing groeide in 2026 hardst" and the half carrying the
                measure — "van EUR X naar EUR Y per maand" — was shed at every column width
                measured. No ellipsis, no gap; a shorter sentence that reads complete and has lost
                its point, with the CLAIM surviving and the evidence for it gone.
                So the two halves swap what they carry: the first says what this category did, in
                money, and the ranking becomes the qualifier. What survives a cut is then still
                true rather than an assertion without a measure. Her ruling of 10 August;
                `check-reading-line-point.mjs` is that ruling as a gate. */
              riser
                ? t("categoryTrend.answerRiserGrewYear", {
                    name: riser.name,
                    from: formatEur(riser.from, "sum"),
                    to: formatEur(riser.to, "sum"),
                  })
                : t("categoryTrend.answerYear", { year }),
              riser ? t("categoryTrend.answerRiserTop", { year }) : null,
              !riser ? t("categoryTrend.answerCategories", { count: rows.length }) : null,
              !riser && topRow && topShare !== null
                ? t("categoryTrend.answerTop", { name: topRow.name, pct: topShare })
                : null,
            ]}
          />

          {/* HER SUMMARY STRIP — the shape that draws exactly the sentence above it: what the
            riser cost per month last year, and what it added. It is the card's ONE form, and the
            only thing standing between the answer and rest; without it the card collapses to a
            title and a number. */}
          {riser && (
            <div className="flex flex-col gap-[6px]">
              {/* R17's shape class "4px · deel" with `kort` — "dezelfde streep op 40%
                breedte: een maat, geen meetlat". Two corrections beyond the resting state: the
                2px separation was absent, so `from` and `to` read as one bar, and it carried a
                TRACK it should not have — the two parts already fill the whole, so there is no
                remainder for a track to show. That is R17's own distinction between `deel` and
                `baan`, and the track was quietly making this card the second. */}
              <span
                data-vorm="deel onder kort"
                className={cn(
                  deel(cardRest).className,
                  "overflow-hidden rounded-[4px]",
                  /* C · the width travels with the thickness — see the note on Terugkerend. This
                     one measured 212px in one frame at 104ms. */
                  "transition-[width] duration-[var(--t-vorm)] ease-vorm",
                  cardRest ? "w-[40%]" : "w-full",
                )}
              >
                <i
                  style={{
                    width: `${(riser.from / riser.to) * 100}%`,
                    background: "rgb(var(--h3))",
                  }}
                />
                <i
                  style={{
                    width: `${((riser.to - riser.from) / riser.to) * 100}%`,
                    background: "rgb(var(--h5))",
                  }}
                />
              </span>
              <CardDetail className="flex items-baseline justify-between gap-3 text-[10.5px] text-text-muted">
                <span>
                  {t("categoryTrend.stripBefore", { name: riser.name })}{" "}
                  <b className="tabular font-semibold text-text-secondary">
                    {formatEur(riser.from, "sum")}
                  </b>
                </span>
                {/* SAYS WHAT THE FIGURE IS. `riser.from` and `riser.to` are the category's TOTAL
                  over each of the two years — summed across all twelve months, right where the
                  riser is computed — and the word beside the difference read "a month". It named
                  a monthly figure that is a yearly one, twelve times too small for the words
                  around it, next to a bar whose other end is already labelled "last year". */}
                <span>
                  <b className="tabular font-semibold text-text-secondary">
                    +{formatEur(riser.to - riser.from, "sum")}
                  </b>{" "}
                  {t("categoryTrend.stripThisYear")}
                </span>
              </CardDetail>
            </div>
          )}

          {/* R17: DETAIL — the ribbon is a ROW LIST (one line per category, twelve cells and a
            year total each), and no one reads that out. Its axis goes with it: a month strip is
            the label of a shape, and here the shape is what leaves. What is left is the card's
            answer — the year, how many categories carried it, and the biggest one's share.
            The marker takes the block's own layout classes; the role/label/hover element stays,
            set to `contents` so it keeps its semantics without adding a box between the marker
            and the rows (the same trick the budget rows use for their click target). */}
          <CardDetail className="flex flex-col gap-[4px]">
            <div
              role="img"
              aria-label={t("chart.ariaLabel.categoryTrend")}
              className="contents"
              onMouseLeave={() => setHoverMonth(null)}
            >
              {Axis}
              {visibleRows.map((r) => (
                <div key={r.id} className="flex items-center gap-[10px]">
                  <span
                    className="flex items-center gap-[7px] flex-shrink-0 text-[11.5px] leading-[16px] text-text-secondary"
                    style={{ width: NAME_W }}
                  >
                    {/* The per-row swatch is GONE (v4.2). Six rows want six tones and four exist, so
                  the mark could never be unique within its own list — and a swatch that cannot be
                  unique is decoration pretending to be data. The cells carry the heat ramp, the
                  name carries the identity, and the names now start on one line. */}
                    <span className="truncate" title={r.name}>
                      {r.name}
                    </span>
                  </span>

                  <div className="flex-1 grid grid-cols-12 gap-[2px]">
                    {r.months.map((v, i) => (
                      <div
                        key={i}
                        className="h-[14px]"
                        style={{
                          // A7, both halves of her note. A month that has NOT HAPPENED draws only
                          // its track — empty is "not yet", zero is "nothing", and those may not
                          // look the same. And the month you are IN is incomplete, so it says so:
                          // the same hatch the top-up bar uses, because otherwise today's short
                          // bar reads as a fall. That is the real price of a calendar year and it
                          // is worth paying properly. A month NOT MEASURED (#1349) draws the same
                          // track: the card has nothing to say about it, and it is not a zero.
                          background:
                            i > firstFutureMonth || i < firstObservedMonth || v == null
                              ? "transparent"
                              : cellFill(v, r.rowMax),
                          backgroundImage: i === firstFutureMonth ? PARTIAL_HATCH : undefined,
                          boxShadow:
                            hoverMonth === i
                              ? `inset 0 0 0 1.5px ${GUIDE}`
                              : i > firstFutureMonth || i < firstObservedMonth || v == null
                                ? "inset 0 0 0 1px rgb(var(--c-border-soft))"
                                : "none",
                        }}
                        title={`${r.name} · ${monthNames[i]}: ${formatEur(v, "sum")}`}
                        onMouseEnter={() => setHoverMonth(i)}
                      />
                    ))}
                  </div>

                  <span
                    className="text-[11.5px] leading-[16px] num tabular-nums text-right text-text-primary flex-shrink-0"
                    style={{ width: TOTAL_W }}
                  >
                    {formatEur(r.total, "row")}
                  </span>
                </div>
              ))}
            </div>

            {/* HER FOOT: the ramp named, and the rows she left off. Five rows then a button —
              "no card scrolls" — and the legend is what makes an intensity readable at all,
              because a shade on its own says nothing about which end of the scale it is. */}
            {/* HER FOOT: the ramp named, and the rows she left off. The legend sits alone on the
              rule; "Alle 7 bekijken" is a LINE OF ITS OWN below it, on the card's left edge, one
              card gap lower — measured off her card, where the bordered block is 26px tall and
              holds the legend only. Ours had both inside it, 52px tall, which reads as a toolbar
              rather than as a sentence you can follow. */}
            {/* The rule belongs to the WRAPPER and the legend to a 110px inline row inside it.
              Ours carried both on one element, which draws the same picture and measures as three
              differences — her legend is 110x15 with no border, ours was 354x27 with one. Same
              ink, different nesting; the measurement can only see the nesting. */}
            <div className="mt-[7px] border-t border-border-soft pt-[11px]">
              <div className="flex w-fit items-center gap-[5px] text-[11.5px] leading-[normal] text-text-muted">
                {t("categoryTrend.legendLess")}
                {HEAT.slice(0, 3).map((c, i) => (
                  <i
                    key={i}
                    className="h-[9px] w-[9px] flex-none rounded-[3px]"
                    style={{ background: c }}
                  />
                ))}
                {t("categoryTrend.legendMore")}
              </div>
            </div>
            {rows.length > VISIBLE_ROWS && (
              <button
                type="button"
                onClick={() => setShowAll((v) => !v)}
                className="flex items-center gap-[6px] self-start text-[11.5px] leading-[normal] text-text-primary"
              >
                {showAll
                  ? t("categoryTrend.showLess")
                  : t("categoryTrend.seeAll", { count: rows.length })}
                <ChevronDown
                  size={10}
                  className={cn(
                    "transition-transform duration-[var(--t-kaart)]",
                    showAll && "rotate-180",
                  )}
                />
              </button>
            )}
          </CardDetail>

          <CardDashLegend answer={answerDash} detail={detailDash} />
        </div>
      )}
    </div>
  );
}
