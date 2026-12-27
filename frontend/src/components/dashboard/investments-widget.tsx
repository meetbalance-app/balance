"use client";

import { useMemo } from "react";
import { ChartCandlestick } from "lucide-react";
import { useInvestments, useInvestmentSummary } from "@/hooks/use-api";
import { useDashboardSummary } from "@/hooks/queries/dashboard";
import {
  formatWholeCurrency,
  formatEur,
  formatPercent,
  formatTimeOfDay,
  formatDateTime,
  cn,
  NOT_MEASURED,
} from "@/lib/utils";
import { sumAmounts } from "@/lib/money";
import { getBaseCurrency } from "@/lib/installation-region";
import { todayIso } from "@/lib/dates";
import { useT } from "@/lib/i18n/context";
import { CardAnswer, CardHeader } from "@/components/ui/card-header";
import { SourceNote } from "@/components/ui/source-note";
import { CardDetail } from "@/components/ui/card-detail";
import { ErrorState } from "@/components/dashboard/error-state";
import type { DashboardPeriodFilter, Investment } from "@/lib/types";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { CardStale, CardUnconverted } from "@/components/dashboard/card-states";
import { ExplainableAmount } from "@/components/dashboard/figure-explain";
import { deel } from "@/lib/vorm";
import { useCardRest } from "@/hooks/use-rest-mode";

/**
 * Beleggingen — v3.7 `beleggingen.md`.
 *
 * The card's answer is what the portfolio is WORTH, without cents: they promise a precision a
 * portfolio does not have, and ten seconds later the figure is different, which makes it read as
 * unreliable rather than fresh. The "TOTALE WAARDE" label above it is gone — the card is called
 * Beleggingen and the answer sits where every card's answer sits, so the meaning belongs behind
 * the figure, in the reading line.
 *
 * The two changes underneath are both about colour and repetition:
 *
 * - ONE LADDER, not four arbitrary marks. The built card gave the categories blue-violet, RED,
 *   dark green and sage. The red made Crypto read as a loss while it is the second largest
 *   holding, and the green made an ETF read as a gain. Composition is not semantics; green and
 *   red are now return, and nothing else.
 * - ONE STACKED BAR, not four separate ones. Four bars beside a percentage column is the same
 *   measurement twice, and it made the proportion HARDER to see — four lengths to compare
 *   instead of one division to read. The row now carries something new instead: return per
 *   holding, which is what says where the unrealised gain came from.
 */
const ALLOC = ["bg-alloc-1", "bg-alloc-2", "bg-alloc-3", "bg-alloc-4"] as const;

/**
 * THE HAIRLINE BELONGS TO A COLOUR, not to a position.
 *
 * Her note: "De lichtste stap (--alloc-4) haalt 1,66 en KRIJGT de haarlijn." 1.66:1 against the
 * card is the one step in the ladder that cannot hold its own edge, so it is drawn one. Both
 * places that drew it keyed on `i === rows.length - 1` instead — which coincides with alloc-4
 * only when there are four steps or more. With one, two or three asset classes the edge landed
 * on alloc-1/2/3, at 10.31 and 6.02 contrast: a dark step wearing a hairline it does not need,
 * and the light step going without when it is the only one there.
 */
const LIGHTEST_STEP = ALLOC.length - 1;
const needsHairline = (i: number) => Math.min(i, LIGHTEST_STEP) === LIGHTEST_STEP;

interface InvestmentsWidgetProps {
  period: DashboardPeriodFilter;
}

export function InvestmentsWidget({ period }: InvestmentsWidgetProps) {
  /* Per CARD, not per board — and named `cardRest` rather than `rest`, which already means
     something else in at least one of these files. */
  const cardRest = useCardRest();
  const t = useT();
  const {
    data: investments,
    isLoading,
    isFetching,
    isError,
    refetch,
    dataUpdatedAt,
  } = useInvestments(false);
  // Server-authoritative headline total, carrying a reconciling FigureTrace (auditable-numbers).
  const { data: summary } = useDashboardSummary(period);

  /* SUMMED ON THE SERVER (#1850): each currency's total converted once into the base, per asset
     class and overall, the classes adding up to the total; a currency without a rate withholds
     every figure and is named (`unconvertible_currencies`). */
  const {
    data: totals,
    isLoading: totalsLoading,
    isFetching: totalsFetching,
    isError: totalsError,
    refetch: refetchTotals,
    dataUpdatedAt: totalsUpdatedAt,
  } = useInvestmentSummary();
  const base = totals?.base_currency ?? getBaseCurrency();

  const active = useMemo(
    () => (investments ?? []).filter((inv: Investment) => inv.is_active),
    [investments],
  );
  const total = summary?.investments_total ?? totals?.value ?? null;
  const costTotal = totals?.cost ?? null;
  // What the priced holdings gained on their cost, exactly, in the base; null when withheld.
  const unrealizedPnl =
    totals?.cost == null ? null : sumAmounts([totals.priced_value, -totals.cost], base);

  /** One row per asset class, the server's order: its value, and its return where a cost is known. */
  const rows = (totals?.kinds ?? []).map((k) => {
    // TWO POPULATIONS, AND THE RETURN MAY ONLY SEE ONE OF THEM (#456): `priced_value` is the value
    // of exactly the holdings a cost is known for, while the VALUE column stays the whole class.
    // Without a cost there is no return, never one from zero.
    const gain = k.cost === null ? null : sumAmounts([k.priced_value, -k.cost], base);
    /* THE BARS ARE SHARES OF THEIR OWN SUM (#177, #1346): the classes' total, not the headline,
       which a transient query difference may move. A withheld value or sum has no share (#2004). */
    const sum = totals?.value ?? null;
    return {
      kind: k.kind,
      value: k.value,
      share: k.value !== null && sum !== null && sum > 0 ? (k.value / sum) * 100 : null,
      pct: gain !== null && k.cost !== null && k.cost > 0 ? (gain / k.cost) * 100 : null,
    };
  });
  /* THE REFRESH STATE, from her states table: "bij een VERVERS blijven de oude cijfers op 60%
     opacity". Same gate nine other cards use. */
  const { skeleton, dimmed } = useSkeletonGate(isFetching || totalsFetching, rows.length > 0);
  const { errored, showStale } = useStaleFallback(isError || totalsError, rows.length > 0);
  const lastGood = totalsError ? totalsUpdatedAt : dataUpdatedAt;
  const retry = () => {
    void refetch();
    void refetchTotals();
  };

  const hasPnl = costTotal !== null && costTotal > 0 && unrealizedPnl !== null;
  const pnlPct = hasPnl ? (unrealizedPnl / costTotal) * 100 : 0;
  /* NOT `>= 0` (#559): a portfolio standing exactly at its cost has neither gained nor lost, and
     takes its own sentence in the neutral ink, with no sign. The return is exact (#1850), so level
     is zero. The percentage goes through `formatPercent`, R12's rule in one place. */
  const pnlIsLevel = unrealizedPnl === 0;
  const pnlIsUp = unrealizedPnl !== null && unrealizedPnl > 0;

  // The freshest valuation on the card — what "standen van" refers to.
  const valuedAt = active
    .map((inv: Investment) => inv.last_valued)
    .filter((v): v is string => !!v)
    .sort()
    .at(-1);

  // THE HEAD STANDS IN EVERY STATE — kaarttoestanden: the four states touch the answer block and
  // the body, never the head, so the card stays recognisable and the grid does not jump when the
  // data lands. Both branches used to return a bare card with no title on it at all.
  const stateHead = <CardHeader icon={ChartCandlestick} title={t("investments_widget.title")} />;
  /* A CARD THAT HIDES ITSELF MUST NOT APPEAR BEFORE IT KNOWS. This skeleton was drawn on frame
     one, ungated, and the card below returns null when there is nothing to show — so a reader
     with no investments got a card that appeared and disappeared inside a blink, which is the
     exact flash the 200ms threshold exists to prevent, on the one card that can never keep what
     it drew. Under the threshold there is no card at all; past it the gate's own 400ms floor
     holds the skeleton, so what does appear stays long enough to read. */
  if ((isLoading || totalsLoading) && !skeleton) return null;
  if (skeleton) {
    return (
      <div className="card flex flex-col gap-[17px]">
        {stateHead}
        <div className="skeleton h-[26px] w-48 rounded" />
        <div className="skeleton h-[11px] w-full rounded" />
      </div>
    );
  }
  if (errored) {
    return (
      <div className="card flex flex-col gap-[17px]">
        {stateHead}
        {/* The second line says how long the card has gone without an answer, so it goes in
          with the retry. */}
        <ErrorState lastSuccessAt={lastGood} onRetry={retry} />
      </div>
    );
  }
  // One of two cards that hide themselves rather than show an empty state. Past the skeleton,
  // so a card that did appear is not pulled out from under the reader mid-floor.
  if (rows.length === 0) return null;

  return (
    <section
      className={cn("card flex flex-col gap-[17px]", dimmed && "opacity-60 transition-opacity")}
    >
      <CardHeader
        icon={ChartCandlestick}
        title={t("investments_widget.title")}
        /* NO OWN ACTION. This card carried one ("Manage" -> Settings > Investments) and her
          closed table of 16 August does not name it: Begrotingen, Vermogen and Terugkerend,
          and nothing else. The menu itself is now rendered by CardHeader for every card, so
          what this loses is one entry, not the mark. */
        subtitle={
          /* R17: DETAIL — a count of asset classes and the CLOCK TIME of the last valuation.
            The anchor R18 asks for ("as it stands now") is in the reading line below and stays;
            this is a timestamp, and a timestamp is the first thing rest takes. */
          <CardDetail className="truncate">
            {[
              t("investments_widget.subtitleKinds", { count: rows.length }),
              valuedAt
                ? t("investments_widget.subtitleValued", {
                    /* A CLOCK TIME ONLY WHEN THE CLOCK IS ENOUGH — the same reading the error
                      line needed. "valued at 05:15" says this morning, and says exactly the same
                      thing when the last valuation ran four days ago, which is what a failed
                      price fetch leaves behind. Today it stays a time; any other day carries its
                      date. Through the project formatters, which also settles the local-midnight
                      parse this hand-rolled `new Date()` got wrong. `last_valued` is LOCAL wall
                      time, so the date half gets the Date: `formatDateTime` reads a string as
                      UTC (#1379). "Today" is the installation's (#1834): the wall time names the
                      installation's day, and the browser's calendar is a day off around midnight
                      for a reader in another zone. */
                    time:
                      valuedAt.slice(0, 10) === todayIso()
                        ? formatTimeOfDay(valuedAt)
                        : formatDateTime(new Date(valuedAt)),
                  })
                : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </CardDetail>
        }
      />
      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={lastGood} onRetry={retry} />}
      {/* Only when a rate is genuinely absent — the waiting case never reaches here. */}
      <CardUnconverted codes={totals?.unconvertible_currencies ?? []} />

      <CardAnswer
        value={
          /* ONLY WHEN THE DASHBOARD'S FIGURE IS THE ONE ON SCREEN: `total` falls back to the
             holdings' summary, and its trace would explain another figure. No className: the
             wrapping span already carries `num tabular text-[30px]`. */
          summary?.investments_total != null ? (
            <ExplainableAmount
              trace={summary.investments_total_trace}
              figure="investments_total.v1"
              formatted={formatWholeCurrency(total, base)}
              label={t("figures.explain", { name: t("investments_widget.title") })}
              panelId="investments-total-figure"
            />
          ) : (
            formatWholeCurrency(total, base)
          )
        }
        note={
          /* R18 — anchor: the headline is `summary.investments_total`, which
            `compute_investments_total_in_base` sums straight off active `Investment.current_value`
            rows with no date filter (the `period` this card is handed never reaches the figure),
            and the summary's fallback sums the same live values. So: a value as it stands now. The
            old "total value" clause is folded INTO the anchor — two clauses saying "value" with
            a dot between them is the same statement twice. */
          hasPnl ? (
            <>
              {t("investments_widget.answerAnchor")}
              {" · "}
              <span
                className={cn(
                  "tabular font-semibold",
                  pnlIsLevel ? "text-text-primary" : pnlIsUp ? "text-income" : "text-expense",
                )}
              >
                {/* THE SIGN IS RENDERED, not left to the ink. Under protanopia the income and
                  expense inks measure ΔE 2.7, so a stripped magnitude in a colour is a figure
                  whose direction some readers cannot read at all. The `Math.abs` here was
                  covered by the local percent formatter's own "+" / "−" a few lines up; that
                  formatter is gone, and with it the only sign on this line. */}
                {formatEur(pnlIsLevel ? 0 : unrealizedPnl, "row", base, !pnlIsLevel)}
              </span>{" "}
              {/* The level sentence carries no percentage: the €0 in front of it already says
                the figure, and "(0%)" beside "equal to the purchase price" is the same fact a
                third time. */}
              {pnlIsLevel
                ? t("investments_widget.answerLevel")
                : t(pnlIsUp ? "investments_widget.answerGain" : "investments_widget.answerLoss", {
                    pct: formatPercent(pnlPct, true),
                  })}
              {" · "}
              {/* The provenance, on a word instead of in a box. LAST in the line on purpose:
                R18b drops clauses from the back when the card is narrow, and a footnote is
                exactly what should go first. */}
              <SourceNote word={t("investments_widget.ratesWord")}>
                {t("investments_widget.rateNote")}
              </SourceNote>
            </>
          ) : (
            t("investments_widget.answerAnchor")
          )
        }
      />

      <div className="flex flex-col gap-[11px]">
        {/* ONE bar for the division. The lightest step gets a hairline of its own, because at
          the bottom of the ladder it is close enough to the card to lose its edge — and the
          swatch in the row below is the only thing tying a row to its segment. */}
        {/* R17's shape class "4px · deel" — the parts fill the whole, so there is no track
          under them. It had the 2px separation already and no resting state, so at rest the
          card carried its full working bar. */}
        <div className={cn(deel(cardRest).className)} data-vorm="deel onder">
          {rows.map((r, i) => (
            <span
              key={r.kind}
              className={cn(
                "block",
                ALLOC[Math.min(i, ALLOC.length - 1)],
                i === 0 && "rounded-l-[4px]",
                i === rows.length - 1 && "rounded-r-[4px]",
              )}
              style={{
                width: `${r.share === null ? 0 : Math.max(1, r.share)}%`,
                boxShadow: needsHairline(i)
                  ? "inset 0 0 0 1px rgb(var(--alloc-hairline))"
                  : undefined,
              }}
            />
          ))}
        </div>

        {/* R17: DETAIL — the row list under the bar. Per holding: a swatch, a name, its share,
          its value and its return — five facts a piece, none of which you read out when asked
          how things stand ("the portfolio is worth € 128.400, up € 9.100"). The bar above keeps
          the shape: ONE bar divides without needing its rows named, which is why it can stay
          where a stack of per-row bars could not.
          The marker groups the mapped rows rather than sitting around an existing element —
          its own gap is the parent's 11px, so every row keeps the spacing it had. */}
        <CardDetail className="flex flex-col gap-[11px]">
          {rows.map((r, i) => (
            <div key={r.kind} className="flex items-baseline gap-[9px] leading-[16px]">
              <span
                className={cn(
                  "h-[7px] w-[7px] flex-none translate-y-[-1px] rounded-[2px]",
                  ALLOC[Math.min(i, ALLOC.length - 1)],
                )}
                // The lightest step carries a hairline HERE too, not only on the bar. Her note
                // is precise about why: this square is the only link between the row and its
                // segment, and a segment you cannot see is a holding you cannot attribute.
                style={
                  needsHairline(i)
                    ? { boxShadow: "inset 0 0 0 1px rgb(var(--alloc-hairline))" }
                    : undefined
                }
                aria-hidden
              />
              <span className="text-[13px] text-text-primary">
                {t(`settings.investments.kind.${r.kind}` as Parameters<typeof t>[0])}
              </span>
              {/* The exact share stays in the row: you cannot read one off a stacked segment. */}
              <span className="tabular text-[10.5px] text-text-muted">
                {r.share === null ? NOT_MEASURED : `${Math.round(r.share)}%`}
              </span>
              <span className="-translate-y-[3px] flex-1 border-b border-dotted border-border" />
              <span className="font-serif tabular flex-none text-[13px] text-text-primary">
                {formatEur(r.value, "row", base)}
              </span>
              <span
                className={cn(
                  "tabular min-w-[38px] flex-none text-right text-[10.5px] font-semibold",
                  r.pct == null ? "text-text-subtle" : r.pct >= 0 ? "text-income" : "text-expense",
                )}
              >
                {r.pct == null ? "—" : formatPercent(r.pct, true)}
              </span>
            </div>
          ))}
        </CardDetail>
      </div>
    </section>
  );
}
