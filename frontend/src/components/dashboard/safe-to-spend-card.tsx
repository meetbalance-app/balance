"use client";

import { Fragment, memo, useMemo, useRef } from "react";
import type { ElementType } from "react";
import { Shield, ChevronDown } from "lucide-react";

import {
  useAccounts,
  useDashboardSummary,
  useSafeToSpend,
  useFirstWholeMonth,
} from "@/hooks/use-api";
import { useFxReady } from "@/hooks/use-fx-ready";
import { countsToday } from "@/lib/account-counts";
import { isWholeMonth } from "@/lib/ledger-bounds";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";
import { cn, formatDate, formatDecimal, formatEur, measuredInk, toIsoDate } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { AmountBehind, AmountUpdated } from "@/components/dashboard/amount-age";
import { ErrorState } from "@/components/dashboard/error-state";
import { DuplicateBillQuestion } from "@/components/dashboard/duplicate-bill-question";
import { LoanPaymentQuestion } from "@/components/dashboard/loan-payment-question";
import {
  CardDashLegend,
  CardEmpty,
  CardStale,
  CardUnconverted,
} from "@/components/dashboard/card-states";
import { monthRoom as roomOf, spentShare } from "@/components/dashboard/month-room";
import { CardDetail } from "@/components/ui/card-detail";
import { ExplainableAmount, ExplainableUnit } from "@/components/dashboard/figure-explain";
import { stroke16 } from "@/lib/icon-stroke";
import { CardDrawer, drawerOpenCardClass, useCardDrawer } from "@/components/ui/card-drawer";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { useDismissable } from "@/lib/use-dismissable";
import { baan } from "@/lib/vorm";

/**
 * Rows the drawer prints before it folds the rest into a single line. The cap and the count of
 * what it hides read the same constant, so the list and the closing total cannot drift apart.
 */
const DRAWER_BILL_ROWS = 9;

function SafeToSpendCardInner() {
  /* NO REST FLAG HERE ANY MORE. It had exactly one reader — the thickness of the track below —
     and the owner's ruling of 11 September 2026 made that thickness the same in both states.
     A hook call kept "in case" is a value nobody can see and a lint error on the next commit;
     `useCardRest()` is one line away when this card needs it again. */
  const t = useT();
  const { data, isLoading, isFetching, isError, refetch, dataUpdatedAt } = useSafeToSpend();
  /* THE MONTH'S OTHER HALF, and it is not on this endpoint. `/dashboard/safe-to-spend` takes
     no dates and knows only the balance side; what was actually spent this month lives on
     `/dashboard/summary`. UNFILTERED on purpose: this card is anchored to the calendar month
     and does not follow the period picker (R18, and `kaarten.json` sets `volgtPeriode: false`),
     so the default window — the 1st to today — is exactly its own. That instance is already
     mounted by the orb beside it, so this shares a cache entry rather than adding a request. */
  const { data: summary } = useDashboardSummary();
  /* THE FIRST WHOLE MONTH, for the pace below (#1538): the server's answer for the cashflow filter
     the burn beside it is counted on (#1744). A hook, so it sits above the early returns. */
  const firstWhole = useFirstWholeMonth().data?.cashflow;
  /* THE REFRESH STATE, from her states table: "bij een VERVERS blijven de oude cijfers op 60%
     opacity". This card only knew the FIRST fill, so a refresh replaced the one figure it
     exists to show — a GRENS, carried to the cent — with a skeleton, to say "hold on" about a
     number that was still true enough to read. Same gate ten other cards use.

     The hook sits here, above every early return, because it IS one: React requires the same
     hook order on every render and this file returns early for loading and for error. */
  const { data: accounts, isLoading: accountsLoading } = useAccounts();
  /* `missing` NAMES the currency without a rate beside the server's dash, rather than a bare
     dash; the rates are part of being loaded for that line. Nothing here converts (#1850). */
  const { pending: fxPending, missing: fxMissing } = useFxReady(
    (accounts ?? []).map((a) => a.currency),
  );
  const { skeleton, dimmed } = useSkeletonGate(isFetching || fxPending, Boolean(data));
  const { errored, showStale } = useStaleFallback(isError, Boolean(data));
  const { open, toggle, close } = useCardDrawer("safe-to-spend");
  /* The trigger has to NAME what it opens: `aria-expanded` alone tells a screen-reader user
     THAT something opened and never WHAT, so the announcement stops at "expanded" and the
     panel it refers to cannot be reached from there. A literal id, not `useId()` — the
     drawer key is already unique per card and there is exactly one of each on the board. */
  const drawerId = "safe-to-spend-drawer";
  /* The bills AND the cards (#1824): a card with something open on it is a row of this drawer
     even in a month with no bill left to come. */
  const hasDrawerRows = (data?.bills.length ?? 0) > 0 || (data?.cards.length ?? 0) > 0;
  const ref = useRef<HTMLDivElement>(null);

  // Already correct on both counts; the shared hook adds the one thing it could not have:
  // depth, so an Escape meant for a dialog standing on this card no longer closes the card.
  useDismissable({ open, onClose: close, inside: [ref] });

  /**
   * THE THRESHOLD WARNING, and it lives HERE now.
   *
   * "You drop below € 750" is a statement about your BALANCE, not about your fixed costs — so it
   * belongs on the card that already carries the balance. It used to sit on *Upcoming payments*,
   * and her merge note is explicit that without this move the warning is simply lost when that
   * card goes. The floor is the lowest one any payment account sets; the low point is what is
   * left once the bills and the cards this card already counts have gone out (#2011).
   */
  const { threshold, balance, lowPoint } = useMemo(() => {
    // THE SAME SET THE BACKEND CALLS "buffer" — `buffer._buffer_conditions`, which is what the
    // safe-to-spend figure printed above is computed from. Savings is money kept back; a card
    // balance is money already spent and not yet settled (#126); broker cash is money waiting to
    // be invested (#416). Leaving any of the three in here would make this card's threshold
    // warning disagree with the figure directly above it.
    const payment = (accounts ?? []).filter(
      (a) =>
        countsToday(a) &&
        a.manual_account_kind !== "savings" &&
        a.manual_account_kind !== "card" &&
        a.manual_account_kind !== "broker" &&
        a.manual_account_kind !== "debt",
    );
    const floors = payment
      .map((a) => a.low_balance_threshold)
      .filter((v): v is number => typeof v === "number" && v > 0);
    // THE SERVER'S BUFFER (#1850): those accounts' measured balances (#412), each currency's
    // total converted once into the base, and null when one is withheld.
    const balance = data?.buffer ?? null;
    /* BILLS NOT MEASURED ARE NOT € 0 (#1349), and neither are cards. With either total withheld
       the low point is unknown and prints the dash; the warning still stands when the balance
       alone is already under the floor, because the bills and the cards can only take it lower.
       THE CARDS ARE IN IT (#2011): they are in the figure above (#1824), and a low point without
       them would warn later than the headline says the money runs out. */
    const bills = data?.upcoming_bills;
    const cards = data?.card_balances_due;
    return {
      threshold: floors.length ? Math.min(...floors) : null,
      balance,
      lowPoint:
        bills == null || cards == null
          ? null
          : sumAmounts([balance, -bills, -cards], data?.currency ?? getBaseCurrency()),
    };
  }, [accounts, data?.buffer, data?.upcoming_bills, data?.card_balances_due, data?.currency]);
  const belowThreshold = threshold != null && (lowPoint ?? balance ?? Number.NaN) < threshold;

  if (errored) {
    return (
      <div className="card">
        {/* Only with no figure to show (#2087): a failed refresh keeps the number. `lastSuccessAt`
          says how long the card has gone without an answer. */}
        <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />
      </div>
    );
  }

  /* PAST THE 200ms THRESHOLD, like every other card. This drew on frame one: an ungated
     `animate-pulse` on the loudest card on the board, so a load that returned in 80ms — which is
     what a warm cache returns in — put a pulsing grey block on screen and took it away again
     before it could be read. The card already holds the gate for its refresh dim; the first fill
     was the half that never used it. Under the threshold the card keeps its height and stays
     blank rather than flashing. */
  if (isLoading || !data) {
    if (!skeleton) return <div className="card min-h-[92px]" />;
    return (
      <div className="card min-h-[92px] animate-pulse flex items-center gap-3.5">
        <div className="h-8 w-8 rounded-lg bg-bg-elevated shrink-0" />
        <div className="flex-1 space-y-2">
          <div className="h-2.5 w-28 rounded bg-bg-elevated" />
          <div className="h-5 w-40 rounded bg-bg-elevated" />
        </div>
      </div>
    );
  }

  /* HER EMPTY STATE — "wacht": no button, because there is nothing the reader can do to hurry
     it. With no accounts connected the whole card was a measured € 0,00 in 40px plus four more
     zeros under it, and "geen € 0,00 in 30px" is the one thing kaarttoestanden.md says twice.
     Measured on the hollow instance (harness/design/hollow-proxy.mjs). */
  if (!accountsLoading && !(Array.isArray(accounts) && accounts.some(countsToday))) {
    return (
      <div className="card min-h-[92px] px-[20px] py-[18px] flex flex-col gap-[8px]">
        <span className="flex items-center gap-[9px] min-w-0">
          <span className="w-[25px] h-[25px] rounded-[9px] bg-accent-soft text-accent flex items-center justify-center flex-shrink-0">
            <Shield size={13} strokeWidth={stroke16(1.3)} />
          </span>
          <span className="truncate label-micro">{t("safeToSpend.title")}</span>
        </span>
        <CardEmpty>{t("safeToSpend.emptyLine")}</CardEmpty>
      </div>
    );
  }

  /* WITHHELD IS NOT ZERO, and on this card the difference decides three things. `?? 0` would
     make an unconvertible buffer read as "€ 0 left", `null >= 0` reads as POSITIVE, and a room of
     zero fills the bar to nothing — three confident statements about a figure the server refused
     to compute. Same shape as the forecast card; `roomOf` carries the same refusal for the bar. */
  const positive = data.safe_to_spend != null && data.safe_to_spend >= 0;
  /**
   * FILL AND TICK — and the fill used to answer a different question than the one it asked.
   *
   * It read `monthly_burn / (safe_to_spend + monthly_burn)`, and `monthly_burn` is a SIX-MONTH
   * TRIMMED MEAN of past months' expenses. So the sentence "N% of your month's room used" was
   * driven by an average of the half-year, not by what this month cost, and its denominator added
   * a stock (today's balance minus bills still due) to a historical flow. Nothing in it moved when
   * you spent money.
   *
   * WHY IT SURVIVED EIGHT MONTHS: with history the two numbers sit close together, so the bar
   * looked plausible — measured on the live install, € 3.225 of average against € 3.415 actually
   * spent, printing "12% used" for a month that was essentially gone. Only a fresh install pulls
   * them apart, and there it printed "0% of your month's room used" beside "97% of the month
   * gone", with € 157 spent. This is not a day-one defect; day one is only where it becomes
   * visible.
   *
   * The right definition was already written down and already built. `SPEC/orb-maandruimte.md`:
   * "maandruimte = veilig_nu + wat er deze maand al is uitgegeven", with a section titled
   * "Waarom niet `monthly_burn`" rejecting this exact denominator because it measures a runway —
   * "die staat al in de voet van dezelfde kaart". The orb on this same board has computed it that
   * way since it was built. Both now read one module, so the bar and the orb cannot disagree.
   *
   * The tick is unchanged: days elapsed over the month's length, from `as_of`.
   */
  const spentThisMonth = summary?.total_expenses_month ?? null;
  const monthRoom = roomOf(data.safe_to_spend ?? null, spentThisMonth);
  // Only ever read inside the `monthRoom > 0` gates below, where `spentShare` cannot be null.
  const spentPct = spentShare(data.safe_to_spend ?? null, spentThisMonth) ?? 0;
  const monthPct = (() => {
    if (!data?.as_of) return 0;
    const today = new Date(`${data.as_of}T00:00:00`);
    const days = new Date(today.getFullYear(), today.getMonth() + 1, 0).getDate();
    return (today.getDate() / days) * 100;
  })();
  /* A PACE NEEDS A MONTH THE LEDGER SAW WHOLE (#1538). The bar and its two sentences set this
     month's spending against how far the month has come, and a ledger that began on the 23rd has
     seen three days of it: measured on a fresh install, the fill stood at 6% under a tick at 83%,
     and the full card puts that into words — a pace for a month nobody had watched. The server's
     rule (`_dashboard_helpers.py`, #763): a month counts only when the earliest booking lies on or
     before its 1st, and the server names that month (#1744). Below it the bar and both sentences
     leave and nothing takes their place; no ledger at all is below it too. */
  const wholeMonth = isWholeMonth(firstWhole, data.as_of);

  const runwayValue =
    data.runway_months !== null
      ? `${formatDecimal(data.runway_months)} ${t("common.monthsShort")}`
      : "—";

  /* HER F13 LINE (her answer B3 of 24 September 2026), read off the values that print the dash on
     the card: the headline and the floor warning stay at rest, the foot's committed total and
     runway are detail. The drawer is a surface of its own with its own line at its foot (her
     answer of 25 September 2026): a bill it could not convert, or its withheld total. */
  /* WHAT THE DRAWER'S CLOSING LINE SAYS IS ALREADY OFF THE FIGURE: the bills and what is open on
     the cards (#1824), both of which the server subtracted. Either withheld, the sum is too. It is
     the foot's committed total as well (#1883, her answer of 1 October 2026): Buffer − Committed
     is the figure at the top, on every surface, so the cards are in Committed. */
  const setAside =
    data.upcoming_bills == null || data.card_balances_due == null
      ? null
      : data.upcoming_bills + data.card_balances_due;
  /* A row its card covers is listed in the drawer, for its answer, and is no bill (#3065). */
  const billCount = data.bills.filter((b) => !b.covered_by_card).length;
  const committedAnything = billCount > 0 || data.cards.length > 0;
  const answerDash =
    data.safe_to_spend == null || (belowThreshold && threshold != null && lowPoint == null);
  const detailDash = (committedAnything && setAside == null) || data.runway_months === null;
  const drawerDash =
    data.upcoming_bills == null ||
    data.bills.slice(0, DRAWER_BILL_ROWS).some((b) => b.amount == null) ||
    data.card_balances_due == null ||
    data.cards.some((c) => c.amount == null);

  // Her subline sets ONLY the amount in serif at 14px, the rest stays 12px sans. Rendering
  // the message around a sentinel keeps that out of the 22 locale files — the placeholder
  // sits in a different position per language, so splitting on the formatted amount itself
  // would be a guess. Split always yields 2 parts because the key contains {amount} once.
  const PER_DAY_SLOT = "\u0000";
  const perDayParts = t("safeToSpend.perDay", { amount: PER_DAY_SLOT }).split(PER_DAY_SLOT);

  /**
   * The two pace sentences, with the FIGURE lifted out of the sentence.
   *
   * Her line sets the percentage bold in --ink2 and leaves the words muted, which is what makes
   * "35%" and "80%" comparable at a glance instead of two numbers buried in two sentences. Same
   * sentinel trick as the daily allowance above, and for the same reason: the placeholder sits in
   * a different position in each of the 22 languages, so splitting on the formatted figure itself
   * would be a guess.
   */
  const paceParts = (key: "paceSpent" | "paceMonth", pct: number) => {
    const [before = "", rest = ""] = t(`safeToSpend.${key}`, { pct: PER_DAY_SLOT }).split(
      PER_DAY_SLOT,
    );
    // The per-cent sign lives in the MESSAGE, not in the placeholder, so it has to be pulled
    // back into the emphasis by hand — her line sets "35%" bold, sign included, and a bare "35"
    // in bold beside a plain "%" is a figure that lost its unit. Some languages put a space
    // (or a non-breaking one) before it; that space belongs to the sign, so it comes along.
    const sign = /^(\u00a0|\u202f| )?%/.exec(rest);
    const after = sign ? rest.slice(sign[0].length) : rest;
    return (
      <>
        {before}
        <b className="font-semibold text-text-secondary">
          {Math.round(pct)}
          {sign ? sign[0] : ""}
        </b>
        {after}
      </>
    );
  };

  // Anchor: the end of the CURRENT month. /dashboard/safe-to-spend takes no date parameters —
  // the buffer is the balance now and the bills are the ones still due before this month ends —
  // so the dashboard period picker does not move this card (R18). `as_of + remaining_days − 1`
  // is that last day (remaining_days counts today); the arithmetic runs in UTC so it cannot
  // cross a DST boundary.
  const monthEnd = new Date(data.as_of);
  monthEnd.setUTCDate(monthEnd.getUTCDate() + data.remaining_days - 1);
  /* THE LOCAL DAY. `toISOString` converts to UTC before it prints, so between midnight and 02:00
     in Amsterdam this named the 30th as the end of a 31-day month — on the card that says how
     much there is to spend UNTIL that date. `toIsoDate` reads the local year, month and day. */
  const monthEndLabel = formatDate(toIsoDate(monthEnd), "heading");

  const Collapsed: ElementType = hasDrawerRows ? "button" : "div";

  return (
    <div
      ref={ref}
      className={cn(
        "card relative flex flex-col gap-[8px] px-[20px] py-[18px]",
        dimmed && "opacity-60 transition-opacity",
        drawerOpenCardClass(open),
      )}
    >
      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {/* Which currency the figure could not convert — only when a rate is genuinely absent. */}
      <CardUnconverted codes={fxMissing} />
      {/* Her card is a column: the tile sits IN the label row, so the 40px figure starts at
        the card's left edge instead of indented past the tile. The whole collapsed area
        stays the toggle target, as it was. */}
      {/* THE CHEVRON HANGS OFF THE ROWS — her `lade.leeg`, confirmed twice.
        This card caught the zero INSIDE the drawer and drew "Aankomende rekeningen: —", which is
        too late: the promise was made the moment the chevron appeared. Her rule is that a drawer
        with nothing in it does not open and its chevron does not exist, and every drawer hangs
        off its own rows rather than off some other condition. Terugkerend already did it this
        way; this is the card that did not. */}
      {/* NO ROWS, NO DRAWER — AND THEN NO CONTROL EITHER. With nothing to open, this stayed a
        <button> carrying no handler, no aria-expanded and no label: a focus stop that answers
        nothing when you press it, and the one full-width control on the board without a hover
        ground, because there is no state for it to promise. The chevron already leaves on this
        condition; the control it belongs to leaves with it. */}
      <Collapsed
        {...(hasDrawerRows
          ? {
              type: "button",
              onClick: toggle,
              "aria-expanded": open,
              "aria-controls": drawerId,
              "aria-label": t("common.moreOptions"),
            }
          : {})}
        className="flex w-full flex-col gap-[8px] text-left"
      >
        <span className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-[9px] min-w-0">
            <span className="w-[25px] h-[25px] rounded-[9px] bg-accent-soft text-accent flex items-center justify-center flex-shrink-0">
              <Shield size={13} strokeWidth={stroke16(1.3)} />
            </span>
            <span className="truncate label-micro">{t("safeToSpend.title")}</span>
          </span>
          {/* R17: DETAIL — a chevron offering to open what rest has just taken away. Her ijkpunt
            puts this same mark on `data-detail`, and the Vermogen card beside it already wraps
            its own; rendered bare, it was the one affordance that survived the resting state. */}
          <span className="flex min-w-0 items-center gap-[9px]">
            {/* ON THE RESTING CARD TOO: how old the figure is belongs to the answer (the owner,
              28 December 2026), where the reading line under it only explains it. */}
            <span className="min-w-0 truncate text-[11.5px] text-text-muted">
              <AmountUpdated accounts={accounts} />
            </span>
            <CardDetail>
              <ChevronDown
                size={9}
                strokeWidth={1.6}
                className={cn(
                  // Her chevron time, and the drawer’s: the mark turns WITH what it opens, not behind it.
                  "shrink-0 text-text-muted transition-transform duration-[var(--t-kaart)]",
                  open && "rotate-180",
                  // No rows, no chevron: the mark is the promise, so it may not be there when there
                  // is nothing behind it.
                  !hasDrawerRows && "hidden",
                )}
                aria-hidden="true"
              />
            </CardDetail>
          </span>
        </span>

        <span className="flex min-w-0 flex-wrap items-baseline gap-x-[14px] gap-y-1">
          {/* The second figure on this card to carry its own derivation — the Buffer tile below
              has had one since #877. The class list moves onto the component unchanged: it draws
              the amount and splits only the currency symbol out as the control, so the 40px
              figure and its sign colour are exactly what they were. */}
          <ExplainableAmount
            trace={data.safe_to_spend_trace}
            figure="safe_to_spend.v2"
            formatted={formatEur(data.safe_to_spend)}
            label={t("figures.explain", { name: t("safeToSpend.title") })}
            panelId="safe-to-spend-figure"
            className={cn(
              "whitespace-nowrap text-[40px] num leading-none",
              measuredInk(data.safe_to_spend, positive ? "text-text-primary" : "text-expense"),
            )}
          />
          {/* The reading line. Its FIRST clause is the period this card actually answers for —
            one line that always renders, because the shortfall wording used to replace the
            whole of it and the period statement may not depend on which way the figure fell. */}
          {/* AND IT IS DETAIL — the owner's ruling of 10 September 2026, which reverses R18 for this
                line: a resting board holds the answer and nothing that explains it. The four
                cards that still spoke in Zen were exactly the four with a reading line.
            The comment above is about which CLAUSES this line always renders and still holds;
            this is about whether the line is on the resting card at all.
            `itemClassName` rather than `className`: `CardDetail` puts what it is given two levels
            in, on the content, so a border cannot hold the collapsing track open — but `min-w-0`
            is about this box's relationship to the 40px figure beside it, not about drawing, and
            without it on the ITEM a long sentence pushes out of the card on a narrow screen. */}
          <CardDetail
            itemClassName="min-w-0"
            className="truncate text-[11.5px] leading-[normal] text-text-secondary"
          >
            {t("safeToSpend.throughDate", { date: monthEndLabel })}
            {positive && data.remaining_days > 0 && (data.per_day ?? 0) > 0 && (
              // "≈ <amount> per dag · nog N dagen". The day count is the daysLeft key, not a
              // second placeholder inside perDay: as one sentence it was the string every
              // machine translation mangled — Swedish split the placeholder mid-word, Latvian
              // invented a clause around it and Lithuanian put it in quotation marks.
              <>
                {" · "}
                {perDayParts[0]}
                {/* THE UNIT IS THE GRIP (#893, her rule of 20 September 2026): `per dag` opens
                    the figure's own panel — safe to spend ÷ the days left — the way the euro
                    sign does on a money figure. The amount keeps its 13px serif; the unit stays
                    the sentence's own type. */}
                <ExplainableUnit
                  trace={data.per_day_trace}
                  figure="per_day.v1"
                  value={formatEur(data.per_day)}
                  unit={perDayParts[1] ?? ""}
                  label={t("figures.explain", { name: t("safeToSpend.dailyAllowance") })}
                  panelId="figure-panel-per-day"
                  valueClassName="num text-[13px]"
                />
                {" · "}
                {data.remaining_days === 1
                  ? t("safeToSpend.dayLeftOne")
                  : t("safeToSpend.daysLeft", { days: data.remaining_days })}
              </>
            )}
            {/* A shortfall is a measurement: a withheld figure is not below zero (#1458). It
                names what it is short of, the cards included (#2011), as the foot does. */}
            {data.safe_to_spend != null && data.safe_to_spend < 0 && (
              <span className="text-expense/90">
                {" · "}
                {data.cards.length === 0
                  ? t("safeToSpend.short")
                  : billCount === 0
                    ? t("safeToSpend.shortCards")
                    : t("safeToSpend.shortWithCards")}
              </span>
            )}
          </CardDetail>
        </span>
      </Collapsed>

      <AmountBehind accounts={accounts} />

      {/* THE PACE BAR — her word for it is the card's core: "without those two figures € 3.401
          is a number without a verdict". Same grammar as the savings ring: the FILL is where you
          stand, the TICK is the tempo. Spent against the month's room, and how far the month
          itself has come — if the fill is ahead of the tick you are going faster than the
          calendar, and that is the whole judgement in one line.
          The tick is a 2px mark, never a second colour: tempo is never a colour (R12/W3). */}
      {wholeMonth && monthRoom !== null && monthRoom > 0 && (
        /* Her measurements, and each one is doing work. The track is 8px, not 5: the tick has to
          stand ON it and still be a mark rather than a segment, which is why it runs 3px past the
          track top and bottom. The fill is --h5, the neutral ladder — spending your month's room
          is a MEASUREMENT, and painting it in the expense red said "this is going badly" about a
          month that is simply half over. The tick is the one warn-coloured thing here, because
          the calendar is the thing you are measured against. */
        /* IN REST IT IS R17's "3px · baan": height 3, radius 999, on the soft line rather than
          the elevated ground, head only. Her reason, and it is about what the card is FOR at
          rest: you are meant to read the RATIO, not the bar. On a resting card that shows one
          amount and nothing else, a thicker track becomes a second answer competing with it.
          The full state keeps its 8px, because there the tick has to stand ON the track and
          still read as a mark rather than a segment — and the tick stays 2px in both. */
        <div className={cn("relative mt-[2px] w-full", baan().className)} style={baan().style}>
          <div
            className={cn(
              "absolute inset-y-0 left-0 transition-[width] duration-[var(--t-vorm)]",
              "rounded-[3px]",
            )}
            style={{ width: `${Math.min(100, spentPct)}%`, background: "rgb(var(--h5))" }}
          />
          <span
            aria-hidden
            className="absolute -top-[3px] -bottom-[3px] w-[2px] rounded-[1px] bg-warn"
            style={{ left: `calc(${Math.min(100, monthPct)}% - 1px)` }}
          />
        </div>
      )}
      {/* Both figures in words, because the bar alone does not say WHICH is which — and the
        comparison is the point. The tick's label carries the tick glyph so the two are tied
        together without a second colour. */}
      {wholeMonth && monthRoom !== null && monthRoom > 0 && (
        <CardDetail className="flex items-baseline justify-between gap-3 text-[10.5px] leading-[1.4] text-text-muted">
          <span>{paceParts("paceSpent", spentPct)}</span>
          {/* The tick REPEATED as a 2x9 mark, not a pipe character: it ties this sentence to the
            mark on the bar, and a "|" is a glyph whose size and colour follow the text rather
            than the thing it is standing for. */}
          <span className="flex flex-none items-center gap-[5px]">
            <i aria-hidden className="h-[9px] w-[2px] flex-none rounded-[1px] bg-warn" />
            {paceParts("paceMonth", monthPct)}
          </span>
        </CardDetail>
      )}

      {/* THE THRESHOLD WARNING, moved here from *Upcoming payments*. "You drop below € 750" is a
        statement about your balance, and this is the card that has the balance on it — her merge
        note says in as many words that without this move the warning is simply lost with the card
        it used to live on. Bronze rather than clay: approaching your own floor is a warning, and
        nothing has gone wrong yet. */}
      {/* NOT a CardDetail — her B2 ruling, and it settles where the signal lives on this card.
        Veilig keeps its `--c-accent-soft` tile rather than turning bronze: that tile is the pair
        with the orb, which reads the same quantity, and bronze over it would break the pairing
        for a signal about money still to COME — a fact that belongs in the foot and the drawer,
        not in the head. So the bronze reason line is the whole carrier, and a carrier may not be
        detail. Wrapped in `CardDetail` it made Veilig the one signalling card whose statement
        disappeared exactly when the board was reduced to what matters, while the tiles on the
        other three survive. R1: an unmet condition is a truth condition, not an enrichment. */}
      {belowThreshold && threshold != null && (
        <div className="flex items-start gap-[7px] text-[10.5px] leading-[1.45] text-text-secondary">
          <i
            aria-hidden
            className="mt-[4px] h-[5px] w-[5px] flex-none rounded-full"
            style={{ background: "rgb(var(--c-warn-text))" }}
          />
          <span className="text-pretty">
            {t("safeToSpend.thresholdWarning", {
              amount: formatEur(lowPoint, "sum"),
              threshold: formatEur(threshold, "sum"),
            })}
          </span>
        </div>
      )}

      {/* Her footer: the two figures that still belong on the collapsed card, on one line
          above a --c-border-soft rule. Daily allowance is already in the subline above, and
          "beschikbare buffer" is deliberately absent — it was the same number as the
          headline and the safe-to-spend figure, shown three times. */}
      {/* The leading is load-bearing, not a nicety: this row is the tallest thing in the card,
          the card is the taller of the two in an items-stretch grid row, and so its line box
          sets the height of the WHOLE hero row. On the body's inherited 1.5 it stood 19.3px
          and made both hero cards 150.3px against the reference's 143. Her markup sets no
          line-height at all, so `normal` is the transcription — NOT a pixel value fitted to
          the reference's rendered height, which is a substitute face's metrics (trap 5). */}
      {/* HER ZEN ROW: "antwoord + waterlijn; de voet valt weg". This row stayed — the
        committed total and the runway are two more figures on a card that has already
        given its answer, and her ijkpunt marks this exact row `data-detail`. The waterline
        above it is the shape and stays; this is the reading after it. */}
      <CardDetail className="mt-[2px] flex flex-wrap items-center gap-x-[18px] gap-y-1 border-t border-border-soft pt-[9px] text-[11.5px] leading-[normal] text-text-muted">
        {/* NOTHING COMMITTED, NOTHING SAID. This printed "Vastgelegd voor 0 terugkerende posten
          € 0,00" — a zero where there is an absence, on the card that exists to say what is left.
          The sign was already thought about one comment down; whether the clause belongs there at
          all was not. Runway keeps its place, because a runway of 2,1 months is a measurement
          that stands on its own. */}
        {committedAnything && (
          <span data-committed>
            {data.cards.length === 0
              ? t("safeToSpend.committed", { count: billCount })
              : billCount === 0
                ? t("safeToSpend.committedCards")
                : t("safeToSpend.committedWithCards", { count: billCount })}{" "}
            <span className={cn("num tabular", measuredInk(setAside, "text-expense"))}>
              {/* The bills and the cards (#1883), the same sum the drawer closes on. */}
              {formatEur(setAside == null ? null : setAside > 0 ? -setAside : 0)}
            </span>
          </span>
        )}
        <span>
          {t("safeToSpend.runwayLabel")}{" "}
          {/* THE UNIT IS THE GRIP (#893): `mnd` opens the runway's own panel — buffer ÷ robust
              monthly spending. A runway with no figure keeps its dash and no grip. */}
          {data.runway_months !== null ? (
            <ExplainableUnit
              trace={data.runway_trace}
              figure="runway.v1"
              value={`${formatDecimal(data.runway_months)} `}
              unit={t("common.monthsShort")}
              label={t("figures.explain", { name: t("safeToSpend.runwayLabel") })}
              panelId="figure-panel-runway"
              className="num tabular text-text-primary"
            />
          ) : (
            <span className="num tabular text-text-primary">{runwayValue}</span>
          )}
        </span>
      </CardDetail>

      <CardDashLegend answer={answerDash} detail={detailDash} />

      {/* PATTERN C — the bills this figure already holds back, hanging off the card's own
        bottom edge rather than floating under it. */}
      <CardDrawer id={drawerId} open={open} label={t("safeToSpend.upcomingBills")}>
        {/* HER DRAWER OPENS ON A SENTENCE, not on a second copy of the total. This head row
          repeated the figure the card's own foot already carries — the same amount twice within
          40px — and re-stated the panel's own name beside it. Her 9px line says whose money this
          is and when it leaves instead: "deze maand nog van je rekening". */}
        <span className="label-group">{t("safeToSpend.drawerHeading")}</span>

        {/* ONE LIST, NOT A GRID. Ours ran the bills in two or three columns with every date in a
          grey pill, so the eye read across before it read down and no two amounts shared a column.
          Her row is a ledger line: an aligned date column, the name, a dotted leader, the amount
          right under the one above it. The leader is a border on an empty flex-1 span — the idiom
          Beleggingen already uses — lifted onto the baseline. */}
        {/* No bill, no list: the drawer can open on the cards alone (#1824). */}
        <ul className={cn("flex flex-col gap-[9px]", data.bills.length === 0 && "hidden")}>
          {data.bills.slice(0, DRAWER_BILL_ROWS).map((b, i) => (
            <Fragment key={i}>
              <li className="flex items-baseline gap-[9px]">
                {/* A MINIMUM width where hers is a fixed 40px: five of the twenty-two locales get no
                month abbreviation out of CLDR, so `formatDate` spells the month for them and a
                fixed column would clip it. Every bill in this list falls inside the same month, so
                the dates keep equal width and the names still start at one x. */}
                <span className="tabular min-w-[40px] flex-none text-[11.5px] text-text-muted">
                  {formatDate(b.expected_date)}
                </span>
                <span className="truncate text-[13px] text-text-primary">{b.label}</span>
                <span className="-translate-y-[3px] min-w-[12px] flex-1 border-b border-dotted border-border" />
                {/* INK, not clay. R11's second half: "in een lijst waar ALLES uitgaat is rood
                ruis — bedragen in inkt, kleur voor de uitzondering." Every row in this drawer
                is a bill; nine of them in clay is nine times a warning that distinguishes
                nothing, and it spends the one colour that should mean "look here". The minus
                glyph still carries the direction, which is what R11 says carries it. */}
                <span className="num tabular flex-none text-[13px] text-text-primary">
                  {/* The sign goes into the formatter, as in the total below: "−—" is a negative
                  nothing (#1458). */}
                  {formatEur(b.amount == null ? null : -b.amount)}
                </span>
              </li>
              {/* A loan payment read as an extra may have been this installment (#2953): asked here. */}
              {b.payment_in_doubt && (
                <li>
                  <LoanPaymentQuestion doubt={b.payment_in_doubt} />
                </li>
              )}
              {/* Bills to one payee that may be one plan read twice (#2991): asked on its first row. */}
              {b.duplicate && (
                <li>
                  <DuplicateBillQuestion duplicate={b.duplicate} />
                </li>
              )}
            </Fragment>
          ))}
        </ul>

        {/* The list is capped and the closing total is not, so a reader adding the rows up lands
          under it. This names how many are folded in rather than letting the two disagree in
          silence. */}
        {data.bills.length > DRAWER_BILL_ROWS && (
          <span className="text-[11.5px] text-text-muted">
            {t("safeToSpend.moreBills", { count: data.bills.length - DRAWER_BILL_ROWS })}
          </span>
        )}

        {/* CARD BALANCES DUE, ITS OWN LINE UNDER THE BILLS (#1824, the owner's decision of 30
          September 2026): what is open on each card is money already spent, and the figure above
          has set it aside. Its total, then one row per card in the bill rows' ledger form, without
          a date — a card's balance is owed now, not on a day. The payment that settles a card is
          not among the bills above (the server leaves it out), so no euro is listed twice. */}
        {data.cards.length > 0 && (
          <>
            <div className="flex items-baseline justify-between gap-[10px] text-[11.5px] text-text-muted">
              <span>{t("safeToSpend.cardBalancesDue")}</span>
              <span className="num tabular flex-none text-[13px] text-text-primary">
                {formatEur(data.card_balances_due == null ? null : -data.card_balances_due)}
              </span>
            </div>
            <ul className="flex flex-col gap-[9px]">
              {data.cards.map((c) => (
                <li key={c.account_id} className="flex items-baseline gap-[9px]">
                  <span className="truncate text-[13px] text-text-primary">{c.name}</span>
                  <span className="-translate-y-[3px] min-w-[12px] flex-1 border-b border-dotted border-border" />
                  <span className="num tabular flex-none text-[13px] text-text-primary">
                    {formatEur(c.amount == null ? null : -c.amount)}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}

        {/* THE LINE THIS DRAWER IS WORTH OPENING FOR. Ours closed on the monthly-spending average
          — a different figure over a different period, which says nothing about the list above
          it. Hers states what a reader otherwise gets wrong: this total is ALREADY off the answer
          on the card, so setting it aside a second time budgets the same bills twice. */}
        <div className="flex items-baseline justify-between gap-[10px] border-t border-border-soft pt-[9px] text-[11.5px] text-text-muted">
          <span>{t("safeToSpend.alreadyDeducted")}</span>
          <span className="num tabular flex-none text-[13px] text-text-primary">
            {/* The sign moves INTO the formatter: a hand-written glyph in front of it renders
              "−—" for a withheld figure, which reads as a negative nothing. */}
            {formatEur(setAside == null ? null : -setAside)}
          </span>
        </div>

        {/* HER F13 LINE, ONCE AT THE DRAWER'S FOOT. The drawer opens only when asked for, so
          there is no rest for the line to leave with: it stands while the drawer prints a dash. */}
        <CardDashLegend answer={drawerDash} detail={false} />
      </CardDrawer>
    </div>
  );
}

export const SafeToSpendCard = memo(SafeToSpendCardInner);
